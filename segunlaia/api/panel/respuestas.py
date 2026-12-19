"""Las respuestas de la IA por marca (C29): qué preguntas existen, qué
perfiles tienen y quién puede verlas.

Lo que NO está acá: la consulta (vive en el store) y el render (vive en
`app._respuesta`, que ya resalta la mención). Acá está la **regla**: el
catálogo de preguntas sale de la batería (`data/reactivos.alpha.yaml`) y la
zona de cada una, del mapa de dimensiones. Una pregunta que alimenta una
zona privada no existe para quien no es de la organización; lo decide el servidor.
"""
from __future__ import annotations

from functools import lru_cache

from segunlaia.api.panel.markdown import texto_plano
from segunlaia.config import DATA_DIR, REGISTRO_BASE, Reactivo, load_reactivos

#: Cómo se llama cada perfil en pantalla. Corto a propósito: el selector ya
#: dice «Perfil».
NOMBRES_DE_PERFIL = {"base": "Ciudadano", "financiero": "Financiero",
                     "laboral": "Laboral"}

#: Nivel del reactivo en la batería → nivel en el contrato.
NIVEL_DE_CONTRATO = {"category": "rubro", "brand": "marca"}


@lru_cache(maxsize=1)
def reactivos() -> dict[str, Reactivo]:
    """Los reactivos activos de la batería, por id, en el orden del YAML."""
    return {r.reactivo_id: r for r in load_reactivos(
        DATA_DIR / "reactivos.alpha.yaml")}


def numero_de(reactivo_id: str | None) -> str | None:
    """El número con que el usuario ve la pregunta (id si no hay otro)."""
    if reactivo_id is None:
        return None
    r = reactivos().get(str(reactivo_id))
    return r.numero if r is not None else str(reactivo_id)


def perfiles_de(r: Reactivo) -> list[dict] | None:
    """Los perfiles que el reactivo tiene, o `None` si solo corre en base."""
    if len(r.registros) <= 1:
        return None
    return [{"id": p, "nombre": NOMBRES_DE_PERFIL[p]} for p in r.registros]


def perfil_valido(r: Reactivo, perfil: str | None) -> str | None:
    """El registro a consultar, o `None` si el pedido no se puede atender.

    Ausente es el base. Un perfil en una pregunta que no los tiene, o uno que
    el reactivo no declara, no es un base disfrazado: se rechaza.
    """
    if perfil is None:
        return REGISTRO_BASE
    return perfil if perfil in r.registros and len(r.registros) > 1 else None


def catalogo(filas: list[dict], *, ve_privadas: bool, es_privada) -> list[dict]:
    """Las preguntas de la marca para pintar el selector.

    `filas`: lo que devuelve `store.catalogo_de_respuestas` —una por
    (reactivo, registro, plataforma) con al menos una respuesta ok—.
    `es_privada(reactivo_id)`: el predicado de zona de la app.

    Las privadas solo salen con `ve_privadas`. Se descartan ANTES de armar
    nada: no queda ninguna rama que las nombre para quien no las ve.
    """
    por_reactivo: dict[str, list[dict]] = {}
    for f in filas:
        por_reactivo.setdefault(f["reactivo_id"], []).append(f)
    preguntas = []
    for rid, r in sorted(reactivos().items(), key=lambda kv: kv[1].numero):
        privada = bool(es_privada(rid))
        if privada and not ve_privadas:
            continue
        base = [f for f in por_reactivo.get(rid, [])
                if (f.get("registro") or REGISTRO_BASE) == REGISTRO_BASE]
        if not base:
            # Sin respuesta del perfil base no hay pregunta que mostrar.
            continue
        preguntas.append({
            "id": rid,
            "numero": r.numero,
            "nivel": NIVEL_DE_CONTRATO[r.level],
            "nombre": r.nombre,
            "texto": texto_plano(base[0].get("prompt_text") or ""),
            "perfiles": perfiles_de(r),
            "plataformas": sorted({f["plataforma"] for f in base}),
            "privada": privada,
        })
    return preguntas
