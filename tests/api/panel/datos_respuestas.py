"""Filas crudas de `raw_responses` para las pruebas de «Las respuestas de la IA».

La forma es la de la consulta de `respuestas_de_marca`, más los campos por los
que el store de fixtures filtra (`level`, `category_id`, `brand_id`, `status`).
Los TEXTOS son de ejemplo; lo que se ejercita es la selección.

Qué hay, y por qué:

* `mutual` (categoría `mutuales-seguridad`), nivel rubro: 1.1 en gemini con
  tres corridas escritas FUERA de orden, en copilot con tres y en claude con
  tres (la marca no aparece en la corrida 2); 1.2 solo en chatgpt.
* `mutual`, nivel marca: 4.1 en los tres perfiles (gemini y chatgpt), 2.2 solo
  base, 3.1 (privada) base y una variante `web_search = false` que NO debe
  verse jamás. Copilot no tiene ninguna de marca, como en el dato real.
* Ruido que no debe colarse: otra marca (`achs`) en nivel marca, otra categoría
  en nivel rubro, una fila con `status = 'error'`, y una `web_search = false`
  en una pregunta PÚBLICA (2.2) para que la segunda llave de la app tenga algo
  que cazar aunque el store se olvide.
"""
from __future__ import annotations

from tests.api.panel.datos_panel import DATOS

BID = "mutual"
CID = "mutuales-seguridad"
NOMBRE = "Mutual de Seguridad"

PRIVADAS = ("3.1", "3.2", "3.3")


def _fila(rid, plataforma, reactivo, run, *, level, registro="base",
          web_search=True, status="ok", brand=BID, cat=CID, aparece=True,
          prompt=None, texto=None):
    base = texto or (
        f"Respuesta {rid}: entre las opciones está **{NOMBRE}**, con "
        f"cobertura nacional." if aparece
        else f"Respuesta {rid}: conviene comparar coberturas.")
    pos = base.find(NOMBRE) + 1
    return {
        "response_id": rid, "plataforma": plataforma, "reactivo_id": reactivo,
        "run_index": run, "level": level, "registro": registro,
        "web_search": web_search, "status": status,
        "brand_id": brand, "category_id": cat,
        "captured_at": "2026-09-19T14:00:00+00:00",
        "prompt_text": prompt or f"Pregunta **{reactivo}** ({registro})",
        "answer_text": base,
        "menciones": ([{"mencion": NOMBRE, "pos_char": pos, "orden": 1,
                        "veces": 1, "confianza": "bajo"}]
                      if aparece and pos > 0 else []),
    }


def filas() -> list[dict]:
    f = []
    # Rubro. Tres corridas de gemini escritas desordenadas a propósito.
    f += [_fila("g1-3", "gemini", "1.1", 3, level="category"),
          _fila("g1-1", "gemini", "1.1", 1, level="category"),
          _fila("g1-2", "gemini", "1.1", 2, level="category", aparece=False)]
    f += [_fila(f"c1-{i}", "copilot", "1.1", i, level="category")
          for i in (1, 2, 3)]
    f += [_fila(f"k1-{i}", "claude", "1.1", i, level="category",
                aparece=i != 2) for i in (1, 2, 3)]
    f += [_fila("ch2-1", "chatgpt", "1.2", 1, level="category")]
    # Rubro de OTRA categoría: no debe salir en la ficha de `mutual`.
    f += [_fila("otra-1", "gemini", "1.1", 1, level="category",
                cat="otra-categoria", brand="xx", aparece=False)]
    # Marca.
    for p in ("gemini", "chatgpt"):
        for reg in ("base", "financiero", "laboral"):
            f.append(_fila(f"{p}-4.1-{reg}", p, "4.1", 1, level="brand",
                           registro=reg))
    f += [_fila("g22", "gemini", "2.2", 1, level="brand"),
          # Variante sin búsqueda en una pregunta pública: la segunda llave.
          _fila("g22-nosearch", "gemini", "2.2", 1, level="brand",
                web_search=False),
          _fila("g31", "gemini", "3.1", 1, level="brand"),
          _fila("g31-nosearch", "gemini", "3.1", 1, level="brand",
                web_search=False)]
    # Ruido de marca ajena y de una fila que falló.
    f += [_fila("achs-4.1", "gemini", "4.1", 1, level="brand", brand="achs"),
          _fila("g22-error", "gemini", "2.2", 1, level="brand",
                status="error")]
    return f


def datos() -> dict:
    return {**DATOS, "respuestas_crudas": filas()}
