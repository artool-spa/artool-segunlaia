"""Un paquete de datos → los almacenes del panel.

El formato es el de `docs/PAQUETE_DE_DATOS.md` y lo valida
`segunlaia.paquete_de_datos.esquema`: este módulo no lo vuelve a describir.
`cargar_paquete` valida la carpeta entera (sha256 de cada archivo contra el
manifiesto, lista blanca, coherencia y espejo CSV) antes de leer un dato; un
paquete que no valida no levanta el panel.

Los tres almacenes son `PanelStoreDePaquete`, un `PanelStoreEstatico` que
además sabe:

- el pin de la medición (`run_id`, `matcher_version`, …), que el panel
  muestra en la procedencia;
- los rubros del manifiesto, que son exactamente los publicados: los lista
  todos, en su orden (`categorias_listadas`). Con lista de rubros el panel
  no sirve grupos;
- que sus valores ya son los del sitio público: las marcas que el sitio
  oculta por decisión no vienen y `categoria_marcas` llega con ellas
  descontadas. El almacén no las vuelve a descontar
  (`ocultas_por_decision` vacía; `categoria_marcas` tal cual del archivo).
- lo que el sitio calcula sobre marcas que el paquete no trae, y que el
  almacén entrega tal cual: el resumen de cada rubro del manifiesto
  (`puntaje_medio`, `puntaje_max`, `marcas_en_cero`, en `categorias()`), la
  pertenencia a grupos de `comunes/grupos.json` (`grupos_de_marca`, que
  `origenes` usa en vez de la jerarquía del repositorio) y la redirección de
  las marcas ocultas a su rubro (`redireccion_de`);
- la cifra de la portada de rubros («N marcas en M rubros», `universo`),
  contada sobre lo que el paquete trae (`universo_del_paquete`): las marcas
  visibles de sus rubros y esos rubros. `manifiesto.universo` cuenta la
  medición completa y el panel de un paquete no lo muestra;
- la zona cualitativa ya calculada de cada marca
  (`cualitativa_precalculada`), con las decisiones de moderación aplicadas
  al exportar. Una marca sin archivo en `cualitativa/` responde `None`.

Solo lee los JSON, nunca los CSV: son su espejo o, en el caso del detalle
de fuentes con URL, material para análisis. Las citas del panel son
`comunes/fuentes.json`, el agregado exacto de ese detalle.

No trae respuestas: las claves `respuestas`, `respuestas_crudas` y
`respuesta_por_id` del almacén estático quedan vacías, y el panel se levanta
con `con_respuestas=False`.
"""
from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from segunlaia.api.panel import store as store_mod
from segunlaia.api.panel.vistas import DIMENSION_CONFIABILIDAD
from segunlaia.paquete_de_datos import esquema

#: El archivo de cada dimensión → el valor de `dimension` del almacén.
DIMENSION_DEL_ARCHIVO = {
    "visibilidad": store_mod.DIMENSION,
    "confiabilidad": DIMENSION_CONFIABILIDAD,
    "recomendacion": store_mod.DIMENSION_RECOMENDACION,
}


@dataclass(frozen=True)
class GruposDelPaquete:
    """`comunes/grupos.json` con la forma que `origenes` le pide a la
    jerarquía: las demás marcas del grupo de una marca y su nombre."""

    miembros: dict[str, list[str]]
    nombres: dict[str, str]

    def del_grupo(self, brand_id: str) -> tuple[str, ...]:
        return tuple(self.miembros.get(brand_id, ()))

    def nombre(self, brand_id: str) -> str | None:
        return self.nombres.get(brand_id)


#: Lo que el manifiesto trae calculado de cada rubro.
RESUMEN_DEL_RUBRO = ("puntaje_medio", "puntaje_max", "marcas_en_cero")


class PanelStoreDePaquete(store_mod.PanelStoreEstatico):
    """El almacén estático con el pin, los rubros y la zona cualitativa de un
    paquete de datos."""

    #: Las marcas que el panel oculta por decisión del código
    #: (`sin_menciones.OCULTAS_POR_DECISION`) ya no vienen en el paquete y su
    #: descuento ya está en `categoria_marcas`: para este almacén no hay
    #: ninguna que descontar. La app la lee (`_marcas_ocultas`).
    ocultas_por_decision: frozenset[tuple[str, str]] = frozenset()

    #: Sin configuración de marcas, el desglose de un rubro marca
    #: `en_varias_categorias` por las filas visibles (la app lo lee).
    en_varias_por_filas = True
    #: La portada lo lee para describir lo que el paquete trae en vez de
    #: anunciar los rubros que vendrán (`/api/categorias/orden`).
    es_paquete = True

    def __init__(self, datos: dict[str, Any], *, pin: dict[str, str],
                 dimension: str, rubros: list[dict],
                 cualitativas: dict[str, dict] | None = None,
                 grupos: GruposDelPaquete | None = None,
                 redirecciones: dict[str, str] | None = None,
                 con_resumen: bool = False,
                 universo: dict[str, int] | None = None) -> None:
        super().__init__(datos, run_id=pin["run_id"],
                         categorias_listadas=tuple(
                             r["category_id"] for r in rubros))
        self.dimension = dimension
        self.matcher_version = pin["matcher_version"]
        self.escenario_pesos = pin["escenario_pesos"]
        self.supresiones_version = pin["supresiones_version"]
        self.confianza_umbral = pin["confianza_umbral"]
        self.extractor_version = pin["extractor_version"]
        self._cualitativas = dict(cualitativas or {})
        #: Lo usa `origenes.origenes_o_error` en lugar de la jerarquía.
        self.grupos_de_marca = grupos
        #: «N marcas en M rubros» de la portada: lo lee `/api/categorias/orden`.
        self.universo = dict(universo) if universo is not None else None
        self._redirecciones = dict(redirecciones or {})
        self._resumen = ({r["category_id"]: {k: r[k] for k in RESUMEN_DEL_RUBRO}
                          for r in rubros if r.get("puntaje_medio") is not None}
                         if con_resumen else {})

    def categorias(self) -> list[dict]:
        """Como en el almacén estático, con el resumen del rubro del
        manifiesto: el sitio lo calcula sobre marcas que no vienen."""
        return [{**c, **self._resumen.get(c["category_id"], {})}
                for c in super().categorias()]

    def redireccion_de(self, brand_id: str) -> str | None:
        """El rubro al que lleva la ficha de una marca que el sitio oculta
        (`comunes/redirecciones.json`), o `None`."""
        return self._redirecciones.get(brand_id)

    def _con_sin_menciones(self, filas: list[dict], *,
                           ordenar: bool = False) -> list[dict]:
        """Como en el almacén estático (el puesto entre las marcas con
        menciones), pero `categoria_marcas` es el del archivo: el almacén
        estático le resta las ocultas por decisión que conoce su código, y el
        paquete ya las trae descontadas."""
        del_archivo = {(f["category_id"], f["brand_id"]): f["categoria_marcas"]
                       for f in self._d.get("puntajes", [])}
        return [
            {**f, "categoria_marcas": del_archivo[(f["category_id"], f["brand_id"])]}
            if (f.get("category_id"), f.get("brand_id")) in del_archivo else f
            for f in super()._con_sin_menciones(filas, ordenar=ordenar)]

    def cualitativa_precalculada(self, brand_id: str) -> dict | None:
        """La zona cualitativa de la marca tal como la sirve el panel, o
        `None` si el paquete no la trae. Una copia: quien la recibe puede
        tocarla sin cambiar la del almacén."""
        c = self._cualitativas.get(brand_id)
        return copy.deepcopy(c) if c is not None else None


@dataclass(frozen=True)
class PaqueteCargado:
    """Lo que el panel necesita de un paquete."""

    manifiesto: dict
    medicion: dict
    visibilidad: PanelStoreDePaquete
    confiabilidad: PanelStoreDePaquete | None
    recomendacion: PanelStoreDePaquete | None
    #: `comunes/oficiales.json`: `[{brand_id, tipo, clave}]`.
    oficiales: list[dict]

    @property
    def rubros(self) -> tuple[str, ...]:
        """Los rubros que el panel lista: todos los del manifiesto, en su
        orden."""
        return tuple(r["category_id"] for r in self.manifiesto["rubros"])

    @property
    def nombres_de_rubro(self) -> dict[str, str]:
        """`category_id` → nombre en pantalla, del manifiesto. Un rubro sin
        nombre no entra: el panel lo nombra con el YAML del repositorio."""
        return {r["category_id"]: r["nombre"] for r in self.manifiesto["rubros"]
                if r.get("nombre")}


def _leer(raiz: Path, ruta: str) -> Any:
    return json.loads((raiz / ruta).read_text(encoding="utf-8"))


def _con_cero_sin_menciones(datos: dict) -> dict:
    """El archivo de una dimensión con el puntaje de las marcas sin menciones
    como lo recibe el panel de BigQuery: 0,0, junto con la marca de «sin
    menciones» que lo deja fuera del orden y del promedio y lo muestra como
    «ND / Sin menciones». El paquete lo trae vacío (el 0 de la escala es
    balance o tono neutro); el panel conserva una sola forma de fila."""
    sin = {(c, b) for c, b in datos.get("sin_menciones") or []}
    if not sin:
        return datos
    claves = {f"{b}|{c}" for c, b in sin}
    return {
        **datos,
        "puntajes": [{**f, "puntaje": 0.0}
                     if f.get("puntaje") is None and (f["category_id"], f["brand_id"]) in sin
                     else f for f in datos.get("puntajes", [])],
        "superficies": {k: ([{**s, "puntaje": 0.0} if s.get("puntaje") is None else s
                             for s in ss] if k in claves else ss)
                        for k, ss in (datos.get("superficies") or {}).items()},
    }


def universo_del_paquete(rubros: list[dict], puntajes: list[dict]) -> dict[str, int]:
    """Lo que el paquete trae: las marcas distintas con fila de Visibilidad
    en sus rubros (con o sin menciones; las ocultas no vienen) y esos rubros."""
    ids = {r["category_id"] for r in rubros}
    return {"marcas": len({f["brand_id"] for f in puntajes if f["category_id"] in ids}),
            "rubros": len(ids)}


def cargar_paquete(carpeta: str | Path) -> PaqueteCargado:
    """Valida la carpeta y arma los almacenes. Levanta
    `esquema.PaqueteInvalido` (con todos los errores) si no valida."""
    raiz = Path(carpeta)
    man = esquema.validar_paquete(raiz)
    pin = dict(man["pin"])
    comunes = {clave: _leer(raiz, ruta)
               for ruta, (clave, _) in esquema.ARCHIVOS_COMUNES.items()}
    cualitativas = {
        p.stem: _leer(raiz, f"cualitativa/{p.name}")
        for p in sorted((raiz / "cualitativa").glob("*.json"))
    } if (raiz / "cualitativa").is_dir() else {}

    def almacen(archivo: str) -> PanelStoreDePaquete | None:
        if archivo not in man["dimensiones"]:
            return None
        datos = _con_cero_sin_menciones(dict(_leer(raiz, f"{archivo}.json")))
        extra: dict[str, dict] | None = None
        propios: dict[str, Any] = {}
        if archivo == "visibilidad":
            # Lo que no es de una dimensión lo sirve el almacén de la
            # Visibilidad, como en BigQuery: las fuentes ya clasificadas
            # (`origenes` las reconoce por su `categoria`), las preguntas
            # de «¿Conviene?» y la zona cualitativa.
            datos["citas"] = comunes["fuentes"]
            datos["preguntas_conviene"] = comunes["preguntas_conviene"]
            extra = cualitativas
            # Y lo que el sitio calcula con marcas que el paquete no trae.
            propios = dict(
                grupos=GruposDelPaquete(dict(comunes["grupos"]["del_grupo"]),
                                        dict(comunes["grupos"]["nombres"])),
                redirecciones=comunes["redirecciones"], con_resumen=True,
                universo=universo_del_paquete(man["rubros"], datos["puntajes"]))
        return PanelStoreDePaquete(
            datos, pin=pin, dimension=DIMENSION_DEL_ARCHIVO[archivo],
            rubros=man["rubros"], cualitativas=extra, **propios)

    return PaqueteCargado(
        manifiesto=man,
        medicion=_leer(raiz, "medicion.json"),
        visibilidad=almacen("visibilidad"),
        confiabilidad=almacen("confiabilidad"),
        recomendacion=almacen("recomendacion"),
        oficiales=list(comunes["oficiales"]),
    )
