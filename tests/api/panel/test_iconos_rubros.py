"""Cada rubro que el panel puede listar tiene un ícono propio en `rubros.js`.

El universo es todo lo que el panel sabe nombrar: las categorías vigentes de
`categories.alpha.yaml` y las retiradas (filas de la medición anterior). Un
rubro que falte en `ICONOS` se dibuja con el genérico
(los cuatro cuadrados), y eso es lo que este test impide.

Se lee el texto de `rubros.js` sin ejecutarlo: así el test no depende de que
haya `node` en la máquina y no puede saltarse en silencio.
"""
from __future__ import annotations

import re
from pathlib import Path

from segunlaia.config import load_alpha_categories, load_categorias_retiradas

RAIZ = Path(__file__).resolve().parents[3]
RUBROS = (RAIZ / "segunlaia" / "api" / "panel" / "static" / "rubros.js").read_text(encoding="utf-8")
CATEGORIAS = RAIZ / "data" / "categories.alpha.yaml"

_ENTRADA = re.compile(r'^\s*"([a-z0-9-]+)": (\[.*\]),\s*$', re.M)
_ALIAS = re.compile(r'^\s*ICONOS\["([a-z0-9-]+)"\] = ICONOS\["([a-z0-9-]+)"\];\s*$', re.M)
_TRAZO = re.compile(r'"([^"]*)"')
_D_VALIDO = re.compile(r"^[MmLlHhVvCcSsQqTtAaZz0-9 .,\-]+$")


def _bloque_iconos() -> str:
    ini = RUBROS.index("const ICONOS = {")
    return RUBROS[ini:RUBROS.index("\n  };", ini)]


def _iconos() -> dict[str, tuple[str, ...]]:
    propios = {k: tuple(_TRAZO.findall(v)) for k, v in _ENTRADA.findall(_bloque_iconos())}
    for alias, destino in _ALIAS.findall(RUBROS):
        assert destino in propios, f"{alias} apunta a {destino}, que no tiene ícono"
        propios[alias] = propios[destino]
    return propios


def _generico() -> tuple[str, ...]:
    m = re.search(r"const ICONO_GENERICO = (\[.*\]);", RUBROS)
    assert m, "rubros.js ya no declara ICONO_GENERICO"
    return tuple(_TRAZO.findall(m.group(1)))


def _universo() -> set[str]:
    vigentes = {c.category_id for c in load_alpha_categories(CATEGORIAS)}
    retiradas = {r.category_id for r in load_categorias_retiradas(CATEGORIAS)}
    return vigentes | retiradas


def test_el_universo_no_esta_vacio() -> None:
    """Si la lectura del catálogo se rompe, el test de cobertura pasaría vacío."""
    u = _universo()
    assert len(u) >= 50, sorted(u)
    assert {"combustibles-gas", "gas", "carnes-avicola"} <= u


def test_ningun_rubro_cae_al_icono_generico() -> None:
    iconos = _iconos()
    faltan = sorted(_universo() - set(iconos))
    assert not faltan, f"rubros que se dibujarían con el ícono genérico: {faltan}"


def test_ningun_icono_es_el_generico_ni_esta_vacio() -> None:
    generico = _generico()
    for cid, trazos in _iconos().items():
        assert trazos, f"{cid} no tiene trazos"
        assert trazos != generico, f"{cid} lleva el genérico copiado"
        for d in trazos:
            assert _D_VALIDO.match(d), f"{cid}: trazo con caracteres que no son de un path SVG: {d!r}"


def test_dos_rubros_vigentes_no_comparten_icono() -> None:
    """Las retiradas sí comparten: llevan el de su sucesora, con la que nunca
    aparecen juntas (son de mediciones distintas)."""
    retiradas = {r.category_id for r in load_categorias_retiradas(CATEGORIAS)}
    vistos: dict[tuple[str, ...], str] = {}
    for cid, trazos in sorted(_iconos().items()):
        if cid in retiradas:
            continue
        assert trazos not in vistos, f"{cid} y {vistos[trazos]} tienen el mismo ícono"
        vistos[trazos] = cid
