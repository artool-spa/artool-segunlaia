"""El logo de cada marca, y el monograma cuando no hay.

**El monograma no es el plan B: es el caso base.** El contrato con el
dominio de logos (`data/brand_logos.yaml`) dice que va a haber marcas con
`confianza: ninguna` y sin archivo, y eso es un resultado esperado, no un
fallo. Una categoría entera sin logos tiene que verse igual de terminada que
una con todos: mismo cuadro, misma grilla, un monograma con las iniciales.
Un cuadro vacío o un ícono de imagen rota serían la forma de decir «acá
falló algo», y no falló nada.

**Se consume defensivamente**: el archivo puede no existir todavía, puede
estar a medio escribir mientras el otro dominio lo regenera, o puede traer
marcas que no están en el universo. Ninguno de esos casos puede tumbar el
panel, porque el logo es decoración y el dato es el ranking.

Este módulo NO escribe `data/brand_logos.yaml` ni toca `assets/logos/`: los
produce otro dominio y acá solo se leen.

**El fondo del tile sale de una medida, no del render.** Un grupo grande de
los activos son variantes de logotipo blanco para fondos oscuros, y sobre el
papel claro del panel no se ven. Cuál necesita papel oscuro lo decide
`tinta_de_logo`, que mide cada archivo UNA vez y deja el resultado como
dato; acá sólo se lee y se publica en `para()`. El panel sigue sin abrir un
solo activo en tiempo de render.
"""
from __future__ import annotations

import hashlib
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from segunlaia.api.panel.logos_bucket import LogosDelBucket
from segunlaia.api.panel.tinta_de_logo import CLARO, FondosDeLogo

# Los niveles del contrato de logos. `estimada` es la mejor apuesta del
# harvester SIN verificar, y se dibuja distinto de `alta` por pedido del equipo:
# «que estime lo mejor posible, pon un color que indique que es estimado».
#
# OJO: al 2026-09-25 el archivo entregado trae 286 `alta`, 53 `media` y 88
# `ninguna`, y CERO `estimada`. El nivel se soporta acá para que entre solo
# cuando el otro dominio lo empiece a emitir, sin tocar el panel.
CONFIANZAS = ("alta", "media", "estimada", "ninguna")

# Los niveles cuyo logo se muestra PERO marcado como todavía no confirmado.
# `media` entra acá porque su nota dice cosas como «activo de baja
# resolución» o «isotipo en vez del logotipo»: es la marca correcta con un
# activo discutible, y eso el lector lo tiene que poder ver.
PROVISORIOS = ("media", "estimada")

# Paleta del monograma. Doce tonos con contraste suficiente sobre texto
# blanco; el índice sale de un hash estable del brand_id, así que una marca
# tiene siempre el mismo color aunque el archivo de logos cambie.
_PALETA = (
    "#1f4e79", "#7b3f00", "#2f5d3a", "#5b2c6f", "#8b2e3c", "#1a5f6e",
    "#4a4e69", "#6b4226", "#2c4a7c", "#7d3c98", "#145a32", "#7e5109",
)


@dataclass(frozen=True)
class Logo:
    brand_id: str
    archivo: str | None
    fuente: str | None
    confianza: str
    motivo: str | None = None

    @property
    def hay_imagen(self) -> bool:
        return bool(self.archivo) and self.confianza != "ninguna"

    @property
    def nombre_publico(self) -> str | None:
        """El nombre con el que el logo se pide por HTTP.

        Es el basename y no la ruta del YAML, a propósito: el front pide
        `/static/logos/<nombre>` y el servidor decide de qué directorio
        sale. Así la ruta en disco puede cambiar —hoy es `assets/logos/`—
        sin tocar el front ni la URL.
        """
        return Path(self.archivo).name if self.archivo else None

    @property
    def provisorio(self) -> bool:
        """El logo se muestra, pero no está confirmado.

        No es un error ni una alerta: es una hipótesis que alguien va a
        confirmar. Por eso el panel lo marca como «sin confirmar» y no en
        rojo — un panel lleno de advertencias se ve roto cuando en realidad
        está siendo honesto.
        """
        return self.hay_imagen and self.confianza in PROVISORIOS


def iniciales(nombre: str) -> str:
    """Una o dos letras para el monograma.

    Salta las palabras que no identifican —«de», «del», «la», «y»— porque
    «Mutual de Seguridad» tiene que dar MS y no MD. Y usa la forma sin
    acentos para que la letra entre siempre en el cuadro.
    """
    vacias = {"de", "del", "la", "las", "el", "los", "y", "e", "da", "do", "of", "the"}
    limpio = unicodedata.normalize("NFKD", (nombre or "").strip())
    limpio = "".join(c for c in limpio if not unicodedata.combining(c))
    palabras = [p for p in limpio.replace("-", " ").split() if p]
    utiles = [p for p in palabras if p.lower() not in vacias] or palabras
    if not utiles:
        return "?"
    if len(utiles) == 1:
        p = utiles[0]
        # Una sola palabra: dos letras si las tiene, para que el cuadro no
        # quede con una letra suelta flotando.
        return (p[:2] if len(p) > 1 else p[:1]).upper()
    return (utiles[0][:1] + utiles[1][:1]).upper()


def color(brand_id: str) -> str:
    """Color estable del monograma, derivado del `brand_id`.

    Derivado y no aleatorio: una marca tiene siempre el mismo color, así que
    el lector la reconoce entre vistas aunque nunca haya tenido logo.
    """
    h = 0
    for ch in brand_id or "":
        h = (h * 31 + ord(ch)) & 0xFFFFFFFF
    return _PALETA[h % len(_PALETA)]


_FONDOS: FondosDeLogo | None = None


def _fondos() -> FondosDeLogo:
    """La tabla de fondos, leída una sola vez por proceso.

    Perezosa a propósito: importar `logos` no puede costar leer un archivo,
    porque el módulo se importa también donde no hay panel que pintar.
    """
    global _FONDOS
    if _FONDOS is None:
        _FONDOS = FondosDeLogo.desde_json()
    return _FONDOS


class CatalogoLogos:
    """Lo que el panel sabe sobre los logos. Nunca lanza por falta de dato."""

    def __init__(
        self,
        por_marca: dict[str, Logo] | None = None,
        fondos: FondosDeLogo | None = None,
        bucket: "LogosDelBucket | None" = None,
        raiz: str | Path | None = None,
    ) -> None:
        #: Los logos que sube el back-office (primero); sin él, solo el repo.
        self._bucket = bucket
        self._raiz = Path(raiz) if raiz else None
        self._md5_repo: dict[str, str] = {}
        self._m = por_marca or {}
        # La tabla se lee una vez por proceso: son 375 filas y el panel la
        # consulta una vez por marca por pantalla. `fondos` se inyecta en los
        # tests para no depender del archivo generado.
        self._fondos = fondos if fondos is not None else _fondos()

    @classmethod
    def desde_yaml(cls, ruta: str | Path, raiz_archivos: str | Path | None = None,
                   bucket: "LogosDelBucket | None" = None):
        """Lee el YAML del otro dominio. Si no está, devuelve un catálogo
        vacío: todas las marcas salen con monograma y el panel funciona.

        Tres cosas que se toleran a propósito, porque el archivo lo escribe
        otro proceso en paralelo: que no exista, que esté vacío o a medio
        escribir (YAML inválido), y que declare un `archivo` que todavía no
        llegó al disco. En los tres casos el resultado es un monograma, que
        es un resultado válido y no un error.
        """
        ruta = Path(ruta)
        try:
            import yaml

            crudo = yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}
        except (OSError, UnicodeDecodeError):
            return cls({}, bucket=bucket, raiz=raiz_archivos)
        except Exception:
            # YAML inválido: el otro dominio puede estar reescribiéndolo.
            return cls({}, bucket=bucket, raiz=raiz_archivos)
        filas = crudo.get("logos") if isinstance(crudo, dict) else crudo
        if not isinstance(filas, list):
            return cls({}, bucket=bucket, raiz=raiz_archivos)
        raiz = Path(raiz_archivos) if raiz_archivos else None
        por_marca: dict[str, Logo] = {}
        for f in filas:
            if not isinstance(f, dict):
                continue
            bid = f.get("brand_id")
            if not isinstance(bid, str) or not bid:
                continue
            conf = f.get("confianza")
            if conf not in CONFIANZAS:
                conf = "ninguna"
            archivo = f.get("archivo") or None
            if isinstance(archivo, str) and raiz is not None:
                # `archivo` viene como ruta DESDE LA RAÍZ DEL REPO
                # ('assets/logos/x.png'), no como nombre suelto. Si se
                # concatenara a ciegas daría 'assets/logos/assets/logos/x.png'
                # y las 339 marcas con logo caerían al monograma sin que nada
                # se queje: el fallback es silencioso por diseño, así que este
                # error no se vería. Se acepta cualquiera de las dos formas.
                cand = Path(archivo)
                rutas = [cand, raiz / cand.name, raiz / archivo]
                real = next((r for r in rutas if r.is_file()), None)
                # El YAML puede ir por delante del disco: se comprueba, no se cree.
                archivo = str(real) if real else None
            # `motivo` es el nombre del contrato; `nota` es el que usa hoy
            # el archivo entregado. Se aceptan los dos: el panel no puede
            # quedarse sin la razón porque cambió una llave.
            motivo = f.get("motivo") or f.get("nota")
            por_marca[bid] = Logo(
                brand_id=bid,
                archivo=archivo if isinstance(archivo, str) else None,
                fuente=f.get("fuente") if isinstance(f.get("fuente"), str) else None,
                confianza=conf,
                motivo=motivo if isinstance(motivo, str) else None,
            )
        return cls(por_marca, bucket=bucket, raiz=raiz_archivos)

    def para(self, brand_id: str, nombre: str) -> dict[str, Any]:
        """Lo que el front necesita para dibujar el cuadro, siempre completo.

        Devuelve las iniciales y el color **aunque haya imagen**: si el
        archivo no carga en el navegador, el fallback ya está en la página y
        no hay que ir a buscarlo.
        """
        from segunlaia.api.panel.markdown import texto_plano

        lg = self._m.get(brand_id)
        # El bucket manda: si el back-office subió el logo, es ese, diga lo
        # que diga el YAML. Lo sube una persona, así que no es provisorio.
        obj = self._bucket.objeto(f"{brand_id}.png") if self._bucket else None
        if obj is not None:
            return {
                "brand_id": brand_id,
                "archivo": obj.nombre,
                # Siempre del propio panel, con la generación para que un
                # reemplazo cambie la dirección; nunca una URL del bucket.
                "url": f"/static/logos/{obj.nombre}?v={obj.generacion}",
                "fondo": self._fondo_del_objeto(obj),
                "oscuro": self._version_oscura(brand_id, obj, None),
                "nivel": "alta",
                "provisorio": False,
                "motivo": None,
                "iniciales": iniciales(nombre),
                "color": color(brand_id),
            }
        provisorio = bool(lg and lg.provisorio)
        archivo = lg.nombre_publico if lg and lg.hay_imagen else None
        return {
            "brand_id": brand_id,
            "archivo": archivo,
            # Solo el logo del bucket trae `url` (con su versión); el del
            # repositorio se pide por `archivo`.
            "url": None,
            # Sobre qué papel va este activo. Sale de la medida de
            # `tinta_de_logo`, no de mirar píxeles al pintar. El monograma
            # va siempre en claro: trae su propio color de fondo, así que la
            # pregunta no le aplica, y un valor estable evita que el front
            # tenga que distinguir «no aplica» de «no sé».
            "fondo": self._fondos.fondo(archivo) if archivo else CLARO,
            # Lo que se pinta en el TEMA OSCURO (`archivo`, `url`, `fondo`: `tema` si el
            # archivo se lee sobre el papel del tema, `claro` si conserva su papel claro);
            # `None` si no hay imagen.
            "oscuro": self._version_oscura(brand_id, None, archivo),
            "nivel": lg.confianza if lg else "ninguna",
            # `provisorio` es lo que el front dibuja. Va como booleano
            # propio y no derivado del nivel en el navegador: la regla de
            # qué cuenta como «todavía no confirmado» es del servidor, y así
            # un nivel nuevo del contrato no obliga a tocar el front.
            "provisorio": provisorio,
            # El motivo pasa por el MISMO parser que la pantalla: va a un
            # `title=`, que no renderiza etiquetas, así que un `**` del
            # contrato se vería con los asteriscos a la vista.
            "motivo": texto_plano(lg.motivo) if provisorio and lg.motivo else None,
            "iniciales": iniciales(nombre),
            "color": color(brand_id),
        }

    def _version_oscura(self, brand_id: str, obj_claro, archivo_claro: str | None):
        """La versión del logo para el tema oscuro, o None si la marca no tiene imagen.

        Orden: objeto `{brand_id}.oscuro.png` del bucket → archivo `{brand_id}.oscuro.png` del
        repositorio → el mismo archivo del tema claro. `fondo` dice sobre qué papel se pinta:
        `tema` (se lee sobre el papel del tema oscuro) o `claro` (no se lee: conserva su papel
        claro; es el último recurso y siempre se ve)."""
        if obj_claro is None and not archivo_claro:
            return None
        nombre = f"{brand_id}.oscuro.png"
        propio = self._bucket.objeto(nombre) if self._bucket else None
        if propio is not None:
            return {
                "archivo": propio.nombre,
                "url": f"/static/logos/{propio.nombre}?v={propio.generacion}",
                "fondo": self._en_oscuro_del_objeto(propio),
            }
        if self._raiz is not None and (self._raiz / nombre).is_file():
            return {"archivo": nombre, "url": None, "fondo": self._fondos.en_oscuro(nombre)}
        if obj_claro is not None:
            return {
                "archivo": obj_claro.nombre,
                "url": f"/static/logos/{obj_claro.nombre}?v={obj_claro.generacion}",
                "fondo": self._en_oscuro_del_objeto(obj_claro),
            }
        return {"archivo": archivo_claro, "url": None,
                "fondo": self._fondos.en_oscuro(archivo_claro)}

    def _en_oscuro_del_objeto(self, obj) -> str:
        """Igual que `_fondo_del_objeto`, para el papel en el tema oscuro."""
        if self._md5_del_repo(obj.nombre) == obj.md5:
            return self._fondos.en_oscuro(obj.nombre)
        return self._bucket.en_oscuro(obj)

    def _fondo_del_objeto(self, obj) -> str:
        """El papel de un logo del bucket: si es el mismo archivo del repo,
        la medida guardada; si es otro o es nuevo, se mide de sus bytes."""
        if self._md5_del_repo(obj.nombre) == obj.md5:
            return self._fondos.fondo(obj.nombre)
        return self._bucket.fondo(obj)

    def _md5_del_repo(self, nombre: str) -> str | None:
        if self._raiz is None:
            return None
        if nombre not in self._md5_repo:
            try:
                self._md5_repo[nombre] = hashlib.md5(
                    (self._raiz / nombre).read_bytes()).hexdigest()
            except OSError:
                self._md5_repo[nombre] = ""
        return self._md5_repo[nombre] or None

    def del_bucket(self, nombre: str) -> tuple[bytes, str] | None:
        """`(bytes, generación)` del logo del bucket, o None si no hay (o no
        se pudo leer): quien llama sigue con el repositorio."""
        if self._bucket is None:
            return None
        obj = self._bucket.objeto(nombre)
        if obj is None:
            return None
        datos = self._bucket.bytes(nombre)
        return None if datos is None else (datos, obj.generacion)

    def cobertura(self) -> dict[str, int]:
        """Cuántas marcas tienen imagen y cuántas van con monograma."""
        out = {c: 0 for c in CONFIANZAS}
        for lg in self._m.values():
            out[lg.confianza] = out.get(lg.confianza, 0) + 1
        out["con_imagen"] = sum(1 for lg in self._m.values() if lg.hay_imagen)
        out["provisorios"] = sum(1 for lg in self._m.values() if lg.provisorio)
        return out
