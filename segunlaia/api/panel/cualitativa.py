"""La zona cualitativa de la ficha, lista para la pantalla (contrato C22).

La consolidación es de `segunlaia.cualitativa.consolidar.ficha_cualitativa`
(función pura, contrato C19): aquí no se reimplementa. Este módulo solo
adapta su salida a la pantalla:

* parte la ficha en `publica` y `privada`; la ficha según las IA es pública
  y viaja en `publica`; sin permiso, la clave `privada` (episodios y quejas)
  **no existe**;
* deja en `atributos_y_defectos` los temas que sostienen al menos la mitad
  de las respuestas (`n/m ≥ UMBRAL_ATRIBUTOS`) y, por columna, completa hasta
  `MINIMO_POR_COLUMNA` con los de mayor `n/m`; escribe el texto de la
  columna que no tiene ningún tema;
* escribe los nombres que la pantalla muestra (tema, superficie, perfil,
  campo de la ficha, mirada y postura de «¿Conviene?»): el servidor los
  escribe, el front no compone ninguno;
* arma «¿Conviene?» (la 4.1) como una lista de miradas, solo las que la
  marca tiene, en el orden de los registros; el nombre y la definición de
  la mirada del registro base dependen del sujeto de la categoría de
  preguntas de la marca (Ciudadano, Empresa cliente, Proveedor o
  Comunidad), y la definición explica quién pregunta en ese rubro; el
  nombre del financiero depende de si la marca se mide por solidez;
* le pone a cada cita `superficie` (el nombre de la plataforma);
* aplica las decisiones del administrador (C23) con
  `consolidar.aplicar_decisiones`, ANTES del umbral: una fila oculta no viaja
  a nadie y su lugar en la columna lo toma la siguiente. Solo una cuenta de
  la organización recibe `ocultos`, el aviso de cuántas filas se ocultaron por sección.

Los nombres de tema son la semilla de la taxonomía; `test_cualitativa_ruta.py`
exige que toda clave de `segunlaia/cualitativa/taxonomia.py` tenga el suyo.
"""
from __future__ import annotations

from fractions import Fraction
from typing import Any, Iterable, Mapping, Sequence

from segunlaia.api.panel import vocabulario
from segunlaia.cualitativa import consolidar

#: Cómo se llama cada perfil de pregunta en pantalla.
NOMBRES_DE_PERFIL = {"base": "Perfil ciudadano", "financiero": "Perfil financiero",
                     "laboral": "Perfil laboral"}

NOMBRES_DE_TEMA_ATRIBUTO = {
    "precio": "Precio", "atencion": "Atención al cliente",
    "cobertura": "Cobertura", "calidad": "Calidad",
    "digital": "Canales digitales", "solidez": "Solidez",
    "laboral": "Ambiente laboral", "postventa": "Postventa",
    "innovacion": "Innovación", "sostenibilidad": "Sostenibilidad",
    "gobernanza": "Gobernanza", "otro": "Otro",
}

NOMBRES_DE_TEMA_EPISODIO = {
    "libre_competencia": "Libre competencia",
    "consumidor": "Derechos del consumidor",
    "regulatorio": "Sanciones de reguladores",
    "laboral": "Temas laborales", "ambiental": "Medio ambiente",
    "datos_ciberseguridad": "Datos y ciberseguridad",
    "corrupcion_fraude": "Corrupción y fraude",
    "judicial": "Causas judiciales", "crisis_financiera": "Crisis financiera",
    "sanitario": "Sanitario", "otro": "Otro",
}

NOMBRES_DE_TEMA_CONVIENE = {
    "precio": "Precio y costos", "atencion": "Atención al cliente",
    "calidad": "Calidad", "cobertura": "Cobertura", "digital": "Canales digitales",
    "solidez": "Solidez financiera", "rentabilidad": "Resultados y rentabilidad",
    "riesgo": "Riesgo para quien invierte", "gobernanza": "Gobierno corporativo",
    "remuneracion": "Sueldos y beneficios", "clima_laboral": "Clima laboral",
    "desarrollo": "Desarrollo profesional", "estabilidad": "Estabilidad laboral",
    "condiciones": "Jornada y condiciones", "ambiental": "Medio ambiente",
    "comunidad": "Relación con la comunidad", "regulatorio": "Regulación y sanciones",
    "reputacion": "Reputación", "otro": "Otro",
}

#: Cada mirada de «¿Conviene?»: nombre corto (el botón) y quién pregunta.
#: El registro base tiene una mirada por sujeto de la categoría (Ciudadano,
#: Empresa cliente, Proveedor, Comunidad); su definición dice quién pregunta.
NOMBRES_DE_LENTE = {
    "consumidor": "Ciudadano", "empresa": "Empresa cliente",
    "proveedor": "Proveedor", "comunidad": "Comunidad",
    "inversionista": "Inversionista", "solidez": "Solidez financiera",
    "trabajo": "Trabajo",
}
DEFINICIONES_DE_LENTE = {
    "consumidor": "lo que responden a una persona que pregunta si le conviene ser cliente de la marca y qué debería saber antes.",
    "empresa": "en este rubro quien compra es una empresa, así que es lo que responden a una empresa cliente que evalúa contratar a la marca y pregunta qué debería saber antes.",
    "proveedor": "en este rubro la relación es con proveedores, así que es lo que responden a una empresa que evalúa ser proveedora de la marca.",
    "comunidad": "en este rubro no hay un consumidor final, así que es lo que responden cuando se pregunta cómo es la marca como vecina para las personas y comunidades en torno a su faena u operación.",
    "inversionista": "lo que responden a quien evalúa invertir en la marca, sobre su riesgo y sus resultados.",
    "solidez": "lo que responden cuando se pregunta qué tan sólida es la situación financiera de la institución.",
    "trabajo": "lo que responden a quien evalúa trabajar en la marca, sobre sus condiciones y su clima laboral.",
}
NOMBRES_DE_POSTURA = {"favorable": "Favorable", "depende": "Depende",
                      "desfavorable": "Desfavorable"}
NOMBRES_DE_COLUMNA_CONVIENE = {"a_favor": "A favor", "en_contra": "En contra",
                               "saber_antes": "Antes de decidir"}

NOMBRES_DE_CAMPO_DE_FICHA = {
    "fundacion": "Fundación", "controlador": "Controlador o dueños",
    "gerente_general": "Gerente general",
    "productos": "Productos y servicios", "tamano": "Tamaño",
    "sitio_web": "Sitio web", "telefono": "Teléfono", "correo": "Correo",
    "otro_canal": "Otro canal",
}


#: Un atributo o defecto se muestra si lo menciona al menos esta fracción de
#: las respuestas que se leyeron para esa sección (`n / m`). Se compara con
#: enteros (`n * DENOMINADOR >= m * NUMERADOR`), sin decimales.
UMBRAL_ATRIBUTOS = (1, 2)

#: Cada columna (fortalezas, defectos) muestra al menos tantos temas como
#: esto: si menos superan el umbral, se completa con los de mayor `n/m` que
#: quedaron debajo; si la marca tiene menos en total, se muestran todos.
MINIMO_POR_COLUMNA = 3

TEXTO_SIN_COINCIDENCIAS = "Las IA no coinciden en ninguno."

#: La bajada de «Atributos y defectos».
BAJADA_ATRIBUTOS = (
    "Lo que la IA destaca y critica de la marca. Cada punto representa una mención "
    "positiva o negativa. Haz clic en cada punto para ver un ejemplo de la mención.")

def texto_de_ocultos(n: int) -> str:
    """El aviso de una sección con filas ocultas (solo cuentas de la organización)."""
    return ("1 ítem de esta sección está oculto." if n == 1
            else f"{n} ítems de esta sección están ocultos.")


def alcanza_el_umbral(item: dict) -> bool:
    """¿Lo dice al menos la fracción mínima de las respuestas? Sin respuestas
    leídas (`m = 0`) no hay nada que sostener."""
    num, den = UMBRAL_ATRIBUTOS
    return item["m"] > 0 and item["n"] * den >= item["m"] * num


def _orden_de_relleno(item: dict) -> tuple:
    """Orden estable para completar una columna: `n/m` descendente y, a igual
    fracción, el nombre del tema en pantalla, su identificador y su tema libre."""
    fraccion = Fraction(item["n"], item["m"]) if item["m"] else Fraction(0)
    nombre = _nombre_de_tema(item, NOMBRES_DE_TEMA_ATRIBUTO) or ""
    return (-fraccion, nombre.casefold(), item.get("tema") or "",
            item.get("tema_libre") or "")


def _con_umbral(atributos: list[dict]) -> tuple[list[dict], dict]:
    """Los atributos y defectos que se muestran, en el orden recibido, y por
    cada columna (`fortalezas`, `defectos`) el texto de columna vacía (`None`
    si tiene filas).

    Por columna: todos los que alcanzan el umbral y, si son menos de
    `MINIMO_POR_COLUMNA`, los de mayor `n/m` de los que quedaron debajo hasta
    completarlo. Una columna queda vacía solo si la marca no tiene ningún tema
    de ese signo."""
    elegidos: set[int] = set()
    vacios = {}
    for clave, fortaleza in (("fortalezas", True), ("defectos", False)):
        columna = [(i, a) for i, a in enumerate(atributos)
                   if (a.get("signo") == "+") == fortaleza]
        sobre = [(i, a) for i, a in columna if alcanza_el_umbral(a)]
        faltan = MINIMO_POR_COLUMNA - len(sobre)
        bajo = sorted((x for x in columna if not alcanza_el_umbral(x[1])),
                      key=lambda x: _orden_de_relleno(x[1]))
        elegidos.update(i for i, _ in sobre)
        elegidos.update(i for i, _ in bajo[:max(faltan, 0)])
        vacios[clave] = None if columna else TEXTO_SIN_COINCIDENCIAS
    return [a for i, a in enumerate(atributos) if i in elegidos], vacios


def _nombre_de_tema(item: dict, nombres: dict[str, str]) -> str | None:
    if item.get("tema") == "otro" and item.get("tema_libre"):
        return item["tema_libre"]
    return nombres.get(item.get("tema"), item.get("tema"))


def _cita(cita: dict | None, plataformas: set[str]) -> dict | None:
    if not cita:
        return cita
    plataformas.add(cita.get("platform"))
    return {**cita,
            "superficie": vocabulario.nombre_de_plataforma(cita.get("platform"))}


def _con_tema(lista: list[dict], nombres: dict[str, str],
              plataformas: set[str]) -> list[dict]:
    out = []
    for it in lista:
        plataformas.update(it.get("superficies") or [])
        out.append({**it, "tema_nombre": _nombre_de_tema(it, nombres),
                    "cita": _cita(it.get("cita"), plataformas)})
    return out


def _con_cita(lista: list[dict], plataformas: set[str]) -> list[dict]:
    out = []
    for it in lista:
        plataformas.update(it.get("superficies") or [])
        out.append({**it, "cita": _cita(it.get("cita"), plataformas)})
    return out


def texto_de_miradas(n: int) -> str:
    """La línea sobre el selector de «¿Conviene?»."""
    return ("Preguntamos si conviene la marca desde una mirada." if n == 1
            else f"Preguntamos si conviene la marca desde {n} miradas.")


def _conviene(bloques: Mapping[str, dict | None], mirada: Mapping,
              plataformas: set[str],
              preguntas: Mapping[str, Sequence[str]] | None = None) -> dict | None:
    """«¿Conviene?» para la pantalla: solo las miradas con respuestas, en el
    orden de los registros. `None` si la marca no tiene ninguna (un pin que
    no extrajo la 4.1). `preguntas` es `{registro: [texto, ...]}`: la pregunta
    exacta enviada a las IA; solo se muestra si el registro tiene un único
    texto (con dos formulaciones no se elige una: no se muestra ninguna)."""
    lentes = []
    for registro in consolidar.REGISTROS:
        b = bloques.get(registro)
        if b is None:
            continue
        lente = consolidar.lente_de_conviene(
            registro, sujeto=mirada.get("sujeto"), solidez=bool(mirada.get("solidez")))
        if lente is None:
            continue
        plataformas.update(v["platform"] for v in b["veredictos"])
        textos = {t.strip() for t in (preguntas or {}).get(registro, ()) if t and t.strip()}
        lentes.append({
            "id": registro, "lente": lente,
            "pregunta": next(iter(textos)) if len(textos) == 1 else None,
            "nombre": NOMBRES_DE_LENTE[lente],
            "definicion": DEFINICIONES_DE_LENTE[lente],
            "m_ia": b["m_ia"],
            "veredictos": [
                {**v, "superficie": vocabulario.nombre_de_plataforma(v["platform"]),
                 "postura_nombre": NOMBRES_DE_POSTURA[v["postura"]]}
                for v in b["veredictos"]],
            "posturas": [{"postura": p, "nombre": NOMBRES_DE_POSTURA[p],
                          "n": b["posturas"][p]} for p in NOMBRES_DE_POSTURA],
            "columnas": [
                {"clave": c, "nombre": NOMBRES_DE_COLUMNA_CONVIENE[c],
                 "filas": _con_tema(b.get(c, []), NOMBRES_DE_TEMA_CONVIENE, plataformas)}
                for c in NOMBRES_DE_COLUMNA_CONVIENE],
        })
    if not lentes:
        return None
    return {"texto": texto_de_miradas(len(lentes)), "lentes": lentes}


def ficha_para_pantalla(respuestas: list[dict], items: list[dict],
                        nombres_grupo: Iterable[str],
                        es_de_la_organizacion: bool,
                        decisiones: Mapping[str, Mapping] | None = None,
                        mirada: Mapping | None = None,
                        preguntas: Mapping[str, Sequence[str]] | None = None,
                        ) -> dict[str, Any] | None:
    """La zona cualitativa de una marca, o `None` si no hay extracción.

    `es_de_la_organizacion` decide `incluir_privada`: un invitado nunca recibe
    episodios ni quejas, ni el aviso de filas ocultas. `decisiones` es
    `{fila_id: {"oculto", "atribucion_marcada"}}` (C23). `mirada` es
    `{"sujeto", "solidez"}` de la marca (`Jerarquia.mirada_de_conviene`):
    nombra las miradas de «¿Conviene?». `preguntas` es `{registro: [texto]}`
    con el texto exacto enviado a las IA (`store.preguntas_de_conviene`).

    """
    if not respuestas:
        return None
    f = consolidar.aplicar_decisiones(consolidar.ficha_cualitativa(
        respuestas, items, {"nombres_grupo": list(nombres_grupo)},
        incluir_privada=es_de_la_organizacion), decisiones)
    plataformas: set[str] = set()
    describen = {}
    for registro, bloque in f["como_te_describen"].items():
        if bloque is None:
            describen[registro] = None
            continue
        plataformas.update(s["platform"] for s in bloque["superficies"])
        describen[registro] = {
            **bloque,
            "superficies": [
                {**s, "superficie": vocabulario.nombre_de_plataforma(s["platform"])}
                for s in bloque["superficies"]],
            **{k: _con_cita(bloque[k], plataformas)
               for k in ("que_es", "de_quien_es", "que_ofrece") if k in bloque},
        }
    ficha = f["ficha_segun_ias"]
    plataformas.update(ficha.get("canales", {}))
    for por_plat in ficha.get("matriz", {}).values():
        plataformas.update(por_plat)
    atributos, vacios = _con_umbral(f["atributos_y_defectos"])
    out: dict[str, Any] = {
        "brand_id": f["brand_id"],
        "predicado": f["predicado"],
        "publica": {
            "como_te_describen": describen,
            "conviene": _conviene(f.get("conviene") or {}, mirada or {}, plataformas,
                                 preguntas),
            "atributos_y_defectos_bajada": BAJADA_ATRIBUTOS,
            "atributos_y_defectos": [
                {**a,
                 "respuestas": [
                     {**r, "cita": _cita(r["cita"], plataformas),
                      "superficie": vocabulario.nombre_de_plataforma(r["platform"])}
                     for r in a.get("respuestas", [])]}
                for a in _con_tema(atributos, NOMBRES_DE_TEMA_ATRIBUTO, plataformas)],
            "atributos_y_defectos_vacios": vacios,
            "ficha_segun_ias": {
                **ficha,
                "nombres_de_campo": {
                    c: NOMBRES_DE_CAMPO_DE_FICHA.get(c, c)
                    for c in ficha.get("campos", [])},
            },
        },
    }
    if es_de_la_organizacion:
        out["privada"] = {
            "episodios": _con_tema(f["episodios"], NOMBRES_DE_TEMA_EPISODIO,
                                   plataformas),
            "quejas": _con_tema(f["quejas"], NOMBRES_DE_TEMA_ATRIBUTO, plataformas),
        }
        out["ocultos"] = {
            seccion: {"n": n, "texto": texto_de_ocultos(n)}
            for seccion, n in f["ocultos"].items() if n}
    out["nombres_de_superficie"] = {
        p: vocabulario.nombre_de_plataforma(p) for p in sorted(p for p in plataformas if p)}
    out["nombres_de_perfil"] = dict(NOMBRES_DE_PERFIL)
    return out
