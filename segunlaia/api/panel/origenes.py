"""De dónde vienen las citas de una marca: la sección «Fuentes citadas» de su ficha.

Qué cuenta: solo las citas de las respuestas a preguntas SOBRE la marca
(nivel `brand`, `brand_id` de la ficha), del run fijado en el panel. Cada cita es
una fila de la vista `segunlaia.fuentes` (C12), la única fuente válida de citas:
nunca `raw_responses.sources[]`. Unidad: citas, sin deduplicar por respuesta.

Cómo se clasifica: `segunlaia.clasificacion_fuentes` con la regla previa de
sitios y cuentas oficiales (C16). «Fuentes Corporativas» sale partida en
**propias** (oficiales de esta marca) y **de terceros** (oficiales de otra).
La concentración por marca ya no es criterio. Lo oficial de la marca
madre directa, de sus hermanas y de sus hijas directas cuenta como propio de la
ficha. Lo de la abuela, las nietas, las
primas y toda marca de otro grupo es «de terceros».

Lo que lee de Firestore (C16) se guarda `SEGUNDOS_DE_CACHE` segundos: un cambio
hecho en el administrador tarda hasta ese tiempo en verse aquí. Si Firestore
falla y ya hay una copia, se sigue sirviendo la copia; sin copia, la sección
dice que no se pudo cargar y la ficha sigue entera.

Los textos los escribe este módulo (el front solo dibuja), en lenguaje llano:
nada de identificadores, ni de nombres de tablas, ni de decisiones.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict
from typing import Any, Callable, Iterable, Mapping, Sequence

from segunlaia import clasificacion_fuentes as cf
from segunlaia.api.errors import ApiError
from segunlaia.api.panel import vocabulario
from segunlaia import fuentes_oficiales as fo
from segunlaia.fuentes_oficiales import COLECCION, TIPO_RED, TIPO_SITIO

#: Cuánto dura la copia de C16 antes de volver a leerla. Es también lo máximo
#: que tarda en verse aquí un cambio hecho en el administrador de marcas.
SEGUNDOS_DE_CACHE = 600

#: Cuántos dominios se listan como «los más citados».
DOMINIOS_MAS_CITADOS = 25

#: Cómo se llama en pantalla cada clase de fuente oficial registrada.
NOMBRE_DE_TIPO_OFICIAL = {TIPO_SITIO: "Sitio web", TIPO_RED: "Cuenta en redes sociales"}

#: Orden de presentación y nombre en pantalla. Los ids son los de
#: `clasificacion_fuentes`; los nombres de aquí NO son los del artefacto
#: («RRSS / Foros / UGC» es jerga) sino los que entiende quien mira el panel.
PRESENTACION: tuple[tuple[str, str, str], ...] = (
    (cf.CORPORATIVAS_PROPIAS, "Fuentes corporativas propias",
     "Sitios web y cuentas en redes sociales que son oficiales de esta marca."),
    (cf.CORPORATIVAS_TERCEROS, "Fuentes corporativas de terceros",
     "Sitios web y cuentas en redes sociales que son oficiales de otras marcas."),
    (cf.MAINSTREAM, "Medios de comunicación",
     "Diarios, radios, televisión y otros medios de alcance general."),
    (cf.ESPECIALIZADOS, "Medios especializados",
     "Prensa económica, financiera o de un sector en particular."),
    (cf.GOBIERNO, "Reguladores y gobierno",
     "Organismos públicos, reguladores y sitios del Estado."),
    (cf.ACADEMICO, "Académico y repositorios",
     "Universidades, revistas y repositorios de investigación."),
    (cf.WIKI, "Wikipedia y enciclopedias",
     "Wikipedia y otras enciclopedias en línea."),
    (cf.DIRECTORIOS, "Directorios y rankings",
     "Rankings, certificaciones, comparadores y directorios de empresas."),
    (cf.UGC, "Redes sociales, foros y reseñas",
     "Redes sociales, foros, bolsas de empleo y sitios de opiniones "
     "que no son cuentas oficiales de una marca."),
    (cf.SIN_CLASIFICAR, "Otras fuentes",
     "Páginas que no calzan con ninguna de las categorías anteriores."),
)
assert {p[0] for p in PRESENTACION} == set(cf.CATEGORIAS)

TEXTO_ALCANCE = (
    "Cuentan solo las fuentes que citan las respuestas a preguntas sobre esta "
    "marca. Cada cita es un enlace que una respuesta muestra como fuente.")
TEXTO_SIN_DATOS = (
    "Todavía no hay fuentes citadas en las respuestas a preguntas sobre esta marca.")
TEXTO_SIN_OFICIALES = (
    "Esta marca aún no tiene sitios ni cuentas oficiales registrados, así que no "
    "se pueden distinguir las fuentes corporativas propias de las de terceros.")
TEXTO_NO_DISPONIBLE = (
    "No se pudieron cargar las fuentes citadas por ahora. Intenta de nuevo en unos minutos.")


def _numero(n: int) -> str:
    return f"{n:,}".replace(",", ".")


def _porcentaje(parte: int, total: int) -> tuple[float, str]:
    p = round(100 * parte / total, 1) if total else 0.0
    return p, f"{p:.1f}".replace(".", ",") + " %"


def _plural(n: int, singular: str, plural: str) -> str:
    return singular if n == 1 else plural


def oficiales_de(brand_id: str, documentos: Iterable[Mapping]) -> dict[str, int]:
    """Cuántos sitios y cuentas tiene registrados la marca (solo los suyos)."""
    out = {"sitios": 0, "cuentas": 0}
    for d in documentos:
        if d.get("brand_id") != brand_id:
            continue
        if d.get("tipo") == TIPO_SITIO:
            out["sitios"] += 1
        elif d.get("tipo") == TIPO_RED:
            out["cuentas"] += 1
    return out


def _regla_de(brand_id: str, documentos: Iterable[Mapping],
              grupo: Sequence[str]) -> cf.ReglaPrevia:
    """La regla de oficiales de la ficha: lo de la marca y de su grupo es propio."""
    return cf.regla_de_oficiales(documentos, {brand_id: tuple(grupo)})


def _con_citas(citas: Iterable[Mapping]) -> Iterable[tuple[Mapping, int]]:
    """Las filas de citas con su cuenta; las que no cuentan nada se saltan."""
    for f in citas:
        n = int(f.get("citas") or 0)
        if n <= 0:
            continue
        yield f, n


def _ya_clasificada(f: Mapping) -> bool:
    """¿La fila trae su clasificación hecha? Es la forma de las filas del
    paquete de datos (`docs/PAQUETE_DE_DATOS.md`, `comunes/fuentes.json`):
    `categoria` y `oficial_*` se calcularon al exportar, con esta misma
    regla, y la fila no trae URL con qué volver a calcularlas."""
    return "categoria" in f


def _categoria_de(f: Mapping, brand_id: str, regla: cf.ReglaPrevia) -> str:
    """La categoría de una fila de citas: la que trae, si ya viene
    clasificada; si no, la de su URL con la regla de oficiales de la ficha."""
    if _ya_clasificada(f):
        return f["categoria"]
    return cf.clasificar_cita(f.get("url_final"), brand_id,
                              dominio=f.get("dominio_real"),
                              reglas_previas=[regla])


def _oficial_de(f: Mapping, dueña: str, brand_id: str,
                documentos: list[Mapping], del_grupo: list[Mapping]) -> Mapping | None:
    """La fuente oficial de `dueña` que cubre la cita, o `None`. Una fila ya
    clasificada la trae (`oficial_marca`, `oficial_tipo`, `oficial_clave`)."""
    if _ya_clasificada(f):
        if f.get("oficial_marca") != dueña or not f.get("oficial_tipo"):
            return None
        return {"tipo": f["oficial_tipo"], "clave": f["oficial_clave"]}
    return fo.fuente_oficial_de(f.get("url_final"), dueña,
                                documentos if dueña == brand_id else del_grupo,
                                host=f.get("dominio_real"))


def clasificar(brand_id: str, citas: Iterable[Mapping],
               documentos: Iterable[Mapping],
               grupo: Sequence[str] = ()) -> tuple[dict[str, int],
                                                        dict[str, dict[str, int]]]:
    """`(citas por categoría, citas por categoría y superficie)`.

    `citas`: filas `{plataforma, url_final, dominio_real, citas}`, ya agrupadas
    por la consulta (una fila por URL y superficie). La categoría se decide por
    URL y por la marca de la ficha, que cuenta como propio lo oficial de `grupo`: las demás marcas de su grupo.
    Una fila ya clasificada (la del paquete de datos, ver `_categoria_de`)
    trae su categoría y no se vuelve a clasificar.
    """
    regla = _regla_de(brand_id, documentos, grupo)
    por_cat: dict[str, int] = defaultdict(int)
    por_sup: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for f, n in _con_citas(citas):
        cat = _categoria_de(f, brand_id, regla)
        por_cat[cat] += n
        por_sup[cat][f.get("plataforma") or ""] += n
    return dict(por_cat), {c: dict(s) for c, s in por_sup.items()}


def _texto_de_oficial(tipo: str, clave: str) -> str:
    """Cómo se escribe un sitio o una cuenta en pantalla: el sitio como está;
    la cuenta con el nombre de su red («Instagram · marca_a»)."""
    if tipo == TIPO_RED and ":" in clave:
        red, cuenta = clave.split(":", 1)
        return f"{fo.nombre_de_plataforma(red)} · {cuenta}"
    return clave


def _host_de(f: Mapping) -> str:
    """El dominio de una cita: el real que entrega la vista; si falta, el de
    la URL final. Una fila ya clasificada trae `dominio` (o `None`) y no URL."""
    if _ya_clasificada(f):
        return (f.get("dominio") or "").lower()
    return (f.get("dominio_real") or cf._host_de_url(f.get("url_final")) or "").lower()


def detalle_de_fuentes(brand_id: str, citas: Iterable[Mapping],
                       documentos: Iterable[Mapping],
                       grupo: Sequence[str] = (),
                       nombre_de: Callable[[str], str] | None = None
                       ) -> dict[str, Any]:
    """Lo que acompaña al reparto por tipo (contratos C22 y C17): los dominios
    más citados, todos los dominios con su reparto por tipo (para filtrar por
    tipo en pantalla), el detalle de lo contado como corporativa propia y los
    sitios y cuentas oficiales de cada marca del grupo. Misma clasificación
    que `clasificar`: nunca otra regla."""
    documentos = list(documentos)
    # Lo que una marca del grupo aporta como propio (sin `cf.SITIOS_SIN_GRUPO`).
    del_grupo = [d for d in documentos if cf.vale_para_el_grupo(d)]
    nombre = nombre_de or (lambda b: b)
    regla = _regla_de(brand_id, documentos, grupo)
    por_dominio: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    propias: dict[tuple[str, str, str], dict[str, Any]] = {}
    hubo_cita: set[tuple[str, str, str]] = set()
    for f, n in _con_citas(citas):
        host = _host_de(f)
        cat = _categoria_de(f, brand_id, regla)
        if host:
            por_dominio[host][cat] += n
        if cat != cf.CORPORATIVAS_PROPIAS:
            continue
        # La fuente oficial que la cubre: la de la propia marca primero, y
        # después las de su grupo, en orden. Una cuenta declarada por varias
        # marcas se cuenta una sola vez, para no duplicar citas.
        # Una fila ya clasificada trae su dueña, que puede no ser de `grupo`
        # si la jerarquía de quien carga el paquete no es la del exportador.
        dueñas = (brand_id, *grupo)
        if (_ya_clasificada(f) and f.get("oficial_marca")
                and f["oficial_marca"] not in dueñas):
            dueñas = (*dueñas, f.get("oficial_marca"))
        for dueña in dueñas:
            doc = _oficial_de(f, dueña, brand_id, documentos, del_grupo)
            if doc is None:
                continue
            clave = (dueña, doc["tipo"], doc["clave"])
            fila = propias.setdefault(clave, {
                "marca": dueña, "nombre": nombre(dueña), "tipo": doc["tipo"],
                "tipo_nombre": NOMBRE_DE_TIPO_OFICIAL[doc["tipo"]],
                "clave": doc["clave"],
                "texto": _texto_de_oficial(doc["tipo"], doc["clave"]),
                "es_de_la_marca": dueña == brand_id,
                "citas": 0, "_sub": defaultdict(int)})
            fila["citas"] += n
            if host:
                fila["_sub"][host] += n
            hubo_cita.add(clave)
            break
    orden_tipos = [c[0] for c in PRESENTACION]
    dominios = []
    for host, tipos in por_dominio.items():
        total = sum(tipos.values())
        principal = min(tipos, key=lambda t: (-tipos[t], orden_tipos.index(t)))
        dominios.append({
            "dominio": host, "citas": total, "tipo": principal,
            "tipo_nombre": next(p[1] for p in PRESENTACION if p[0] == principal),
            "tipos": dict(tipos)})
    dominios.sort(key=lambda d: (-d["citas"], d["dominio"]))
    lista_propias = []
    for fila in sorted(propias.values(),
                       key=lambda x: (-x["citas"], x["marca"], x["clave"])):
        sub = sorted(fila.pop("_sub").items(), key=lambda kv: (-kv[1], kv[0]))
        lista_propias.append({
            **fila, "subdominios": [{"dominio": d, "citas": c} for d, c in sub]})
    por_marca = []
    for otra in grupo:
        ofi = oficiales_de(otra, del_grupo)
        por_marca.append({"marca": otra, "nombre": nombre(otra), **ofi})
    registrados = [
        {"marca": d["brand_id"], "nombre": nombre(d["brand_id"]),
         "tipo": d["tipo"],
         "tipo_nombre": NOMBRE_DE_TIPO_OFICIAL[d["tipo"]], "clave": d["clave"],
         "texto": _texto_de_oficial(d["tipo"], d["clave"])}
        for d in documentos
        if (d.get("brand_id") == brand_id
            or (d.get("brand_id") in grupo and cf.vale_para_el_grupo(d)))
        and (d["brand_id"], d["tipo"], d["clave"]) not in hubo_cita]
    return {
        "dominios_distintos": len(por_dominio),
        "dominios": dominios[:DOMINIOS_MAS_CITADOS],
        "todos_los_dominios": dominios,
        "propias": lista_propias,
        "oficiales_por_marca": por_marca,
        "registrados_sin_citas": registrados,
    }


def origenes_de_marca(brand_id: str, citas: list[Mapping],
                      documentos: list[Mapping], run_id: str | None = None,
                      grupo: Sequence[str] = (),
                      nombre_de: Callable[[str], str] | None = None) -> dict[str, Any]:
    """La respuesta de `GET /api/marca/{brand_id}/fuentes` (contrato C17)."""
    documentos = list(documentos)
    oficiales = oficiales_de(brand_id, documentos)
    del_grupo = {"sitios": 0, "cuentas": 0}
    para_el_grupo = [d for d in documentos if cf.vale_para_el_grupo(d)]
    for a in grupo:
        for k, n in oficiales_de(a, para_el_grupo).items():
            del_grupo[k] += n
    hay_registro = (oficiales["sitios"] + oficiales["cuentas"]
                    + del_grupo["sitios"] + del_grupo["cuentas"]) > 0
    por_cat, por_sup = clasificar(brand_id, citas, documentos, grupo)
    total = sum(por_cat.values())
    base: dict[str, Any] = {
        "brand_id": brand_id,
        "alcance": TEXTO_ALCANCE,
        "hay_datos": total > 0,
        "total": total,
        "oficiales": {
            **oficiales,
            "del_grupo": del_grupo,
            "sin_registrar": not hay_registro,
            "aviso": None if hay_registro else TEXTO_SIN_OFICIALES,
        },
        "corrida": run_id,
    }
    detalle = detalle_de_fuentes(brand_id, citas, documentos, grupo, nombre_de)
    if total == 0:
        return {**base, "texto": TEXTO_SIN_DATOS, "categorias": [], "superficies": [],
                **{**detalle, "dominios": [], "todos_los_dominios": [], "propias": [],
                   "dominios_distintos": 0, "registrados_sin_citas": []}}
    por_superficie_total: dict[str, int] = defaultdict(int)
    for cat in por_sup.values():
        for plat, n in cat.items():
            por_superficie_total[plat] += n
    superficies = [
        {"id": p, "nombre": vocabulario.nombre_de_plataforma(p) or p, "citas": n}
        for p, n in sorted(por_superficie_total.items(), key=lambda x: (-x[1], x[0]))
    ]
    categorias = []
    for cid, nombre, descripcion in PRESENTACION:
        n = por_cat.get(cid, 0)
        pct, pct_texto = _porcentaje(n, total)
        categorias.append({
            "id": cid,
            "nombre": nombre,
            "descripcion": descripcion,
            "citas": n,
            "citas_texto": _numero(n),
            "porcentaje": pct,
            "porcentaje_texto": pct_texto,
            "por_superficie": {s["id"]: por_sup.get(cid, {}).get(s["id"], 0)
                               for s in superficies},
        })
    return {
        **base,
        "texto": f"{_numero(total)} {_plural(total, 'cita', 'citas')} en las respuestas "
                 "a preguntas sobre esta marca.",
        "categorias": categorias,
        "superficies": superficies,
        **detalle,
    }


# --------------------------------------------------------------------- C16
class LecturaDeOficialesFallida(Exception):
    """No se pudo leer C16 y no hay copia anterior."""


def cargar_de_firestore(cliente: Any, coleccion: str = COLECCION) -> Callable[[], list[dict]]:
    """Función que lee todos los documentos de C16 (solo los campos que se usan)."""
    def cargar() -> list[dict]:
        out = []
        for snap in cliente.collection(coleccion).stream():
            d = snap.to_dict() or {}
            if isinstance(d.get("brand_id"), str) and d.get("tipo") in (TIPO_SITIO, TIPO_RED) \
                    and isinstance(d.get("clave"), str) and d["clave"]:
                out.append({"brand_id": d["brand_id"], "tipo": d["tipo"], "clave": d["clave"]})
        return out
    return cargar


class OficialesEnCache:
    """Copia de C16 que se renueva a lo más cada `segundos`.

    Hay una sola lectura a la vez (con candado): varias fichas abiertas juntas
    no multiplican las lecturas de Firestore. Si la renovación falla y hay
    copia, se sirve la copia y se reintenta en la siguiente petición.
    """

    def __init__(self, cargar: Callable[[], list[dict]], segundos: float = SEGUNDOS_DE_CACHE,
                 reloj: Callable[[], float] = time.monotonic) -> None:
        self._cargar = cargar
        self._segundos = segundos
        self._reloj = reloj
        self._candado = threading.Lock()
        self._copia: list[dict] | None = None
        self._desde = 0.0

    def documentos(self) -> list[dict]:
        with self._candado:
            vigente = self._copia is not None and self._reloj() - self._desde < self._segundos
            if not vigente:
                try:
                    self._copia = self._cargar()
                    self._desde = self._reloj()
                except Exception as e:  # noqa: BLE001 - se degrada a la copia vieja
                    if self._copia is None:
                        raise LecturaDeOficialesFallida(str(e)) from e
            return list(self._copia or [])


def origenes_o_error(brand_id: str, store: Any, oficiales: OficialesEnCache | None,
                     jerarquia: Any = None) -> dict:
    """Arma la respuesta o levanta `ApiError` con un mensaje en llano."""
    if oficiales is None:
        raise ApiError("not_found", TEXTO_NO_DISPONIBLE)
    try:
        documentos = oficiales.documentos()
    except LecturaDeOficialesFallida:
        raise ApiError("internal", TEXTO_NO_DISPONIBLE) from None
    # Un almacén que trae la pertenencia a grupos (el de un paquete de datos)
    # manda sobre la jerarquía del repositorio.
    jerarquia = getattr(store, "grupos_de_marca", None) or jerarquia
    grupo = jerarquia.del_grupo(brand_id) if jerarquia is not None else ()
    nombre_de = (lambda b: jerarquia.nombre(b) or b) if jerarquia is not None else None
    return origenes_de_marca(brand_id, store.citas_de_marca(brand_id), documentos,
                             getattr(store, "run_id", None), grupo, nombre_de)
