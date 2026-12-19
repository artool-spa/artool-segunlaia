"""Sobre qué fondo se lee cada activo de logo, decidido UNA vez y fuera del render.

**El problema.** De los 375 activos de `assets/logos/`, un grupo grande son
las variantes de logotipo **blanco sobre transparente** que las marcas
publican para fondos oscuros. Sobre el tile claro del panel (`--papel-2`,
`#f6f7f9`) no se ven: no es que se vean mal, es que la tinta y el papel
tienen el mismo tono y el tile queda en blanco. Arreglar la geometría del
tile —que estaba mal y se arregló— sólo agrandó el hueco.

**Por qué acá y no en el navegador.** Las tres salidas posibles eran:

1. *Oscurecer el tile para todos.* Rompe los ~288 logotipos de tinta
   oscura, que son la mayoría. Descartada.
2. *Mirar los píxeles en tiempo de render.* Mete una heurística de imagen
   en un panel que hoy no abre un solo activo, y la paga en cada pintada
   de cada fila. Descartada.
3. *Medir cada archivo una vez, guardar la medida como dato, y que el tile
   elija fondo a partir de ese dato.* Es lo que hace este módulo.

**Lo que se guarda es la MEDIDA, no el veredicto.** `fondo_de_logo.json`
trae, por activo, qué fracción de su tinta se lee sobre el papel claro y
qué fracción se lee sobre el oscuro. El veredicto se calcula al leer, con
los umbrales de más abajo. Mover un umbral es una línea y NO obliga a
volver a medir los 375 archivos: la medida no depende del umbral.

**El papel fijado a mano gana sobre la medida.** Una fila de
`data/brand_logos.yaml` puede declarar `fondo: claro|oscuro`; al regenerar,
se copia a la sección `fijados` de la tabla (aparte de `activos`, que sigue
guardando solo medidas) y `FondosDeLogo.fondo()` la consulta primero. Es
para cuando la medida y el ojo no coinciden: el verde lima de Falabella va en
papel claro aunque contrasta ≈1,55 con él. Vale para el archivo
del repositorio y para el objeto del bucket idéntico a él; un logo distinto
subido después se vuelve a medir.

**Este módulo NO escribe `data/brand_logos.yaml` ni toca `assets/logos/`**:
los produce otro dominio y acá sólo se leen, igual que en `logos.py`. Lo
que genera vive de este lado y se deriva de los activos.

**Sin dependencias.** El PNG se decodifica con `zlib` y nada más. El
intérprete del proyecto no tiene PIL, y una medida que sólo se puede
reproducir con un paquete que el proyecto no instala no es reproducible:
es un número con autoridad. Así un test puede volver a medir el activo de
verdad y comparar contra la tabla.
"""
from __future__ import annotations

import json
import struct
import zlib
from dataclasses import dataclass
from pathlib import Path

# ── Los umbrales. ESTE es el único lugar donde se decide ──────────────────
#
# `CONTRASTE_MINIMO` — a partir de qué razón de contraste WCAG se considera
# que un píxel de tinta **se ve** sobre el papel en que quedó.
#
# No es 3.0, que es el mínimo de WCAG para componentes de interfaz, porque
# acá no se mide texto de interfaz sino un logotipo de 64×32 con formas
# grandes. Medido contra la pantalla: con 3.0, el gris del logotipo de
# Nestlé, el naranjo de Canal 13, el azul de Sparta y el verde de ACHS
# daban «ilegible sobre claro» y los cuatro se leen perfectamente. 1.8 los
# deja del lado correcto y sigue dejando afuera al blanco sobre `#f6f7f9`,
# que da 1.07.
CONTRASTE_MINIMO = 1.8

# `TINTA_MINIMA_LEGIBLE` — qué fracción de la tinta del activo tiene que
# leerse sobre el papel claro para dejarlo en el papel claro. Por debajo de
# esto el tile se lee como un hueco y el activo se pasa al papel oscuro.
#
# Es el umbral que se mueve. Subirlo pasa más activos al papel oscuro;
# bajarlo, menos. En 0,30 pasan 87 de 375, y entre ellos están los 69 que
# El equipo midió como «tinta casi blanca > 70 %».
TINTA_MINIMA_LEGIBLE = 0.30

# `TINTA_RESCATADA` — y cuánta tiene que leerse sobre el papel oscuro para
# que valga la pena moverlo. Es la red de seguridad: un activo de tinta
# NEGRA sobre transparente desaparecería en el papel oscuro, así que si el
# oscuro no lo rescata, se queda donde está aunque el claro lo pierda.
#
# Sobre los 375 activos de hoy esta guarda no descarta a nadie —todo lo que
# se pierde en el claro se recupera en el oscuro—, y por eso el test que la
# cubre usa un activo sintético: el corpus no tiene el caso todavía.
TINTA_RESCATADA = 0.70

# Un píxel con alfa por debajo de esto es borde difuminado, no tinta. Sin
# este corte, el halo transparente de cada letra pesa tanto como la letra.
ALFA_MINIMA = 32

# El corte de «tinta casi blanca» con el que el equipo midió el problema: alfa > 32
# y luminancia Rec.709 > 225. Se guarda en la tabla y NO decide nada —el
# veredicto sale de `claro`/`oscuro`—, pero deja la cifra del encargo
# auditable sobre los 375 activos en vez de sobre una muestra.
#
# No decide porque no alcanza, y se midió: `uc.png` da 50,9 % y sobre el
# papel claro no se lee NADA de él (el 49 % restante es borde difuminado,
# no tinta oscura), mientras que `bain-chile.png` da 83 % y se lee perfecto
# (su blanco es un plato de fondo, no la marca). La fracción de blanco dice
# de qué está hecho el archivo; el contraste dice si se ve.
LUMINANCIA_CASI_BLANCA = 225

# Los dos papeles. `FONDO_CLARO` es `--papel-2` de `styles.css` y
# `FONDO_OSCURO` es `--papel-logo-oscuro`: si uno cambia allá, cambia acá,
# y la tabla hay que regenerarla. El test de pintura lo verifica contra lo
# que el navegador pinta de verdad, que es el único juez.
FONDO_CLARO = (0xF6, 0xF7, 0xF9)
FONDO_OSCURO = (0x22, 0x26, 0x2C)
# El papel del logo en el TEMA oscuro: `--papel-2` de `:root[data-tema="oscuro"]`. Es casi negro,
# más que `FONDO_OSCURO` (el del tile oscuro del tema claro). Con él se decide si un archivo sirve
# tal cual en el tema oscuro (`FondosDeLogo.en_oscuro`).
FONDO_NOCHE = (0x0D, 0x12, 0x18)

# `TINTA_MINIMA_NOCHE` — qué fracción de la tinta debe leerse sobre `FONDO_NOCHE` para pintar el
# archivo sobre el papel del tema oscuro. Es más exigente que `TINTA_MINIMA_LEGIBLE`: aquel decide
# «el tile se lee como un hueco»; este, «el logo se ve completo». Por debajo, el logo conserva su
# papel claro dentro del tema oscuro (el último recurso).
TINTA_MINIMA_NOCHE = 0.70

CLARO = "claro"
OSCURO = "oscuro"
TEMA = "tema"

TABLA = Path(__file__).with_name("fondo_de_logo.json")
#: La tabla de una instalación local, junto a los logos que se descargaron
#: (`<raíz>/assets/`). Si existe, el panel la lee en lugar de `TABLA`: así
#: medir los logos propios no reescribe el archivo versionado.
TABLA_LOCAL = Path(__file__).resolve().parents[3] / "assets" / "fondo_de_logo.json"


def tabla_vigente() -> Path:
    """La tabla que lee el panel: la local si existe, si no la versionada."""
    return TABLA_LOCAL if TABLA_LOCAL.is_file() else TABLA
MANIFIESTO = Path(__file__).resolve().parents[3] / "data" / "brand_logos.yaml"

# sRGB → lineal, tabulado: se llama una vez por canal por píxel y son
# decenas de millones de llamadas al regenerar la tabla.
_LINEAL = tuple(
    ((c / 255 + 0.055) / 1.055) ** 2.4 if c / 255 > 0.04045 else (c / 255) / 12.92
    for c in range(256)
)


def luminancia(r: int, g: int, b: int) -> float:
    """Luminancia relativa Rec.709, la que usa WCAG."""
    return 0.2126 * _LINEAL[r] + 0.7152 * _LINEAL[g] + 0.0722 * _LINEAL[b]


def contraste(l1: float, l2: float) -> float:
    """Razón de contraste WCAG entre dos luminancias relativas."""
    alta, baja = (l1, l2) if l1 >= l2 else (l2, l1)
    return (alta + 0.05) / (baja + 0.05)


# ── Leer el PNG sin PIL ───────────────────────────────────────────────────


# Un logo que el panel decodifica en la petición no puede costar segundos ni cientos de MB.
# El mayor logo vigente hoy tiene 1080×1080 (1.166.400 px); el tope deja margen sobre ese.
# El back-office rechaza al subir lo que pase de acá (`marcas.PIXELES_MAXIMOS_DE_LOGO`).
PIXELES_MAXIMOS = 1_500_000
CANALES_POR_TIPO = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}


def leer_rgba(ruta: str | Path) -> tuple[int, int, bytes]:
    """`decodificar_rgba` sobre el contenido de un archivo."""
    return decodificar_rgba(Path(ruta).read_bytes(), str(ruta))


def decodificar_rgba(datos: bytes, ruta: str = "<bytes>",
                     pixeles_maximos: int = PIXELES_MAXIMOS) -> tuple[int, int, bytes]:
    """Devuelve `(ancho, alto, rgba)` de un PNG de 8 bits por canal.

    Soporta los cuatro tipos de color que aparecen en `assets/logos/`
    —gris, RGB, paleta y sus variantes con alfa— y los cinco filtros por
    fila del formato. No soporta entrelazado ni 16 bits por canal: hoy no
    hay ninguno así y fallar fuerte es mejor que medir cualquier cosa.

    Verificado byte a byte contra Pillow sobre los 375 activos.

    Toma bytes y no una ruta porque el otro consumidor es el test de
    pintura, que mide una captura de pantalla que Chrome entrega en base64:
    pasarla por el disco sólo para volver a leerla no agrega nada.

    `pixeles_maximos` es el tope de ancho×alto (el de un logo por defecto); el test de
    pintura sube el tope porque mide capturas de pantalla, que no vienen de una subida.
    """
    if datos[:8] != b"\x89PNG\r\n\x1a\x0a":
        raise ValueError(f"{ruta}: no es un PNG")
    i = 8
    idat = bytearray()
    ancho = alto = tipo = 0
    paleta: bytes | None = None
    trns: bytes | None = None
    while i + 8 <= len(datos):
        largo = struct.unpack(">I", datos[i:i + 4])[0]
        etiqueta = datos[i + 4:i + 8]
        cuerpo = datos[i + 8:i + 8 + largo]
        i += 12 + largo
        if etiqueta == b"IHDR":
            ancho, alto, profundidad, tipo, _, _, entrelazado = struct.unpack(
                ">IIBBBBB", cuerpo)
            if profundidad != 8 or entrelazado != 0:
                raise ValueError(
                    f"{ruta}: PNG de {profundidad} bits o entrelazado, no soportado")
        elif etiqueta == b"PLTE":
            paleta = cuerpo
        elif etiqueta == b"tRNS":
            trns = cuerpo
        elif etiqueta == b"IDAT":
            idat += cuerpo
        elif etiqueta == b"IEND":
            break
    if tipo not in CANALES_POR_TIPO:
        raise ValueError(f"{ruta}: tipo de color PNG {tipo} desconocido")
    if ancho < 1 or alto < 1 or ancho * alto > pixeles_maximos:
        raise ValueError(
            f"{ruta}: PNG de {ancho}×{alto}, más de {pixeles_maximos} píxeles")
    canales = CANALES_POR_TIPO[tipo]
    largo_fila = ancho * canales
    # Lo que el IHDR promete, exacto: 8 bits por canal, sin entrelazado, y un
    # byte de filtro por fila. Se descomprime con ese tope para que un IDAT que
    # se infla (bomba) corte antes de ocupar memoria.
    esperado = alto * (largo_fila + 1)
    inflador = zlib.decompressobj()
    try:
        cruda = inflador.decompress(bytes(idat), esperado + 1)
    except zlib.error as exc:
        raise ValueError(f"{ruta}: IDAT no se pudo descomprimir: {exc}") from exc
    if len(cruda) != esperado:
        raise ValueError(
            f"{ruta}: los datos del PNG no calzan con su cabecera "
            f"({'sobran' if len(cruda) > esperado else 'faltan'} bytes)")
    plano = bytearray(alto * largo_fila)
    previa = bytearray(largo_fila)
    p = 0
    for y in range(alto):
        filtro = cruda[p]
        p += 1
        fila = bytearray(cruda[p:p + largo_fila])
        p += largo_fila
        if filtro == 1:  # Sub
            for x in range(canales, largo_fila):
                fila[x] = (fila[x] + fila[x - canales]) & 255
        elif filtro == 2:  # Up
            for x in range(largo_fila):
                fila[x] = (fila[x] + previa[x]) & 255
        elif filtro == 3:  # Average
            for x in range(largo_fila):
                izq = fila[x - canales] if x >= canales else 0
                fila[x] = (fila[x] + ((izq + previa[x]) >> 1)) & 255
        elif filtro == 4:  # Paeth
            for x in range(largo_fila):
                a = fila[x - canales] if x >= canales else 0
                b = previa[x]
                c = previa[x - canales] if x >= canales else 0
                est = a + b - c
                pa, pb, pc = abs(est - a), abs(est - b), abs(est - c)
                fila[x] = (fila[x] + (a if pa <= pb and pa <= pc
                                      else b if pb <= pc else c)) & 255
        elif filtro != 0:
            raise ValueError(f"{ruta}: filtro PNG {filtro} desconocido")
        plano[y * largo_fila:(y + 1) * largo_fila] = fila
        previa = fila
    if tipo == 6:
        return ancho, alto, bytes(plano)
    salida = bytearray(ancho * alto * 4)
    for n in range(ancho * alto):
        if tipo == 2:
            r, g, b = plano[n * 3:n * 3 + 3]
            a = 255
        elif tipo == 0:
            r = g = b = plano[n]
            a = 255
        elif tipo == 4:
            r = g = b = plano[n * 2]
            a = plano[n * 2 + 1]
        else:
            idx = plano[n]
            if paleta is None:
                raise ValueError(f"{ruta}: PNG con paleta y sin PLTE")
            r, g, b = paleta[idx * 3:idx * 3 + 3]
            a = trns[idx] if trns is not None and idx < len(trns) else 255
        salida[n * 4:n * 4 + 4] = bytes((r, g, b, a))
    return ancho, alto, bytes(salida)


# ── Medir ─────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Medida:
    """Qué fracción de la tinta del activo se lee sobre cada papel.

    `tinta` es cuántos píxeles se contaron, y está para que un activo vacío
    —todo transparente— se distinga de uno ilegible: el primero no tiene
    nada que leer y el segundo sí, pero no se ve.
    """

    tinta: int
    claro: float
    oscuro: float
    # La métrica del equipo, registrada para poder auditar su cifra. No entra en
    # el veredicto: ver `LUMINANCIA_CASI_BLANCA`.
    blanco: float = 0.0
    # Fracción de la tinta que se lee sobre `FONDO_NOCHE`, el papel del tema oscuro.
    noche: float = 0.0


def medir(ruta: str | Path) -> Medida:
    """Compone el activo sobre cada papel y cuenta cuánta tinta se lee.

    Se compone de verdad —`tinta·alfa + papel·(1-alfa)`— en vez de mirar el
    color del archivo, porque es lo que hace el navegador: un píxel al 20 %
    de alfa casi no se ve, y mirarlo como si fuera opaco lo contaría como
    legible.
    """
    _, _, px = leer_rgba(ruta)
    return _medir_pixeles(px)


def medir_bytes(datos: bytes) -> Medida:
    """`medir` sobre los bytes de un PNG (el logo que viene del bucket)."""
    _, _, px = decodificar_rgba(datos)
    return _medir_pixeles(px)


def _medir_pixeles(px: bytes) -> Medida:
    lum_claro = luminancia(*FONDO_CLARO)
    lum_oscuro = luminancia(*FONDO_OSCURO)
    lum_noche = luminancia(*FONDO_NOCHE)
    tinta = visibles_claro = visibles_oscuro = visibles_noche = casi_blancos = 0
    for i in range(0, len(px), 4):
        alfa = px[i + 3]
        if alfa <= ALFA_MINIMA:
            continue
        tinta += 1
        r, g, b, f = px[i], px[i + 1], px[i + 2], alfa / 255
        sobre_claro = luminancia(
            round(r * f + FONDO_CLARO[0] * (1 - f)),
            round(g * f + FONDO_CLARO[1] * (1 - f)),
            round(b * f + FONDO_CLARO[2] * (1 - f)))
        sobre_oscuro = luminancia(
            round(r * f + FONDO_OSCURO[0] * (1 - f)),
            round(g * f + FONDO_OSCURO[1] * (1 - f)),
            round(b * f + FONDO_OSCURO[2] * (1 - f)))
        if contraste(sobre_claro, lum_claro) >= CONTRASTE_MINIMO:
            visibles_claro += 1
        if contraste(sobre_oscuro, lum_oscuro) >= CONTRASTE_MINIMO:
            visibles_oscuro += 1
        sobre_noche = luminancia(
            round(r * f + FONDO_NOCHE[0] * (1 - f)),
            round(g * f + FONDO_NOCHE[1] * (1 - f)),
            round(b * f + FONDO_NOCHE[2] * (1 - f)))
        if contraste(sobre_noche, lum_noche) >= CONTRASTE_MINIMO:
            visibles_noche += 1
        if 0.2126 * r + 0.7152 * g + 0.0722 * b > LUMINANCIA_CASI_BLANCA:
            casi_blancos += 1
    if not tinta:
        return Medida(0, 0.0, 0.0, 0.0, 0.0)
    return Medida(tinta, visibles_claro / tinta, visibles_oscuro / tinta,
                  casi_blancos / tinta, visibles_noche / tinta)


def fondo_de(medida: Medida) -> str:
    """El veredicto, a partir de la medida y de los umbrales de arriba.

    Las dos condiciones son necesarias y la segunda es la que protege: sin
    ella, un activo de tinta negra sobre transparente —que el papel claro
    muestra perfecto— podría terminar en el papel oscuro y desaparecer.
    """
    if medida.tinta == 0:
        return CLARO
    if medida.claro >= TINTA_MINIMA_LEGIBLE:
        return CLARO
    if medida.oscuro < TINTA_RESCATADA:
        return CLARO
    return OSCURO


# ── La tabla ──────────────────────────────────────────────────────────────


class FondosDeLogo:
    """Qué papel le toca a cada activo. Nunca lanza por falta de dato.

    Se consume igual de defensivamente que el catálogo de logos: si la
    tabla no está, está vacía o está a medio escribir, todos los activos
    salen en papel claro, que es exactamente lo que el panel hacía antes de
    esta tanda. Un fondo de más nunca puede tumbar el panel.
    """

    def __init__(self, medidas: dict[str, Medida] | None = None,
                 fijados: dict[str, str] | None = None) -> None:
        self._m = medidas or {}
        #: El papel fijado a mano por activo; gana sobre la medida.
        self._fijados = fijados or {}

    @classmethod
    def desde_json(cls, ruta: str | Path | None = None) -> "FondosDeLogo":
        ruta = Path(ruta) if ruta is not None else tabla_vigente()
        try:
            crudo = json.loads(ruta.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError):
            return cls({})
        filas = crudo.get("activos") if isinstance(crudo, dict) else None
        if not isinstance(filas, dict):
            return cls({})
        medidas: dict[str, Medida] = {}
        for nombre, m in filas.items():
            if not isinstance(nombre, str) or not isinstance(m, dict):
                continue
            try:
                medidas[nombre] = Medida(
                    int(m["tinta"]), float(m["claro"]), float(m["oscuro"]),
                    float(m.get("blanco", 0.0)), float(m.get("noche", 0.0)))
            except (KeyError, TypeError, ValueError):
                continue
        crudos = crudo.get("fijados")
        fijados = ({n: f for n, f in crudos.items()
                    if isinstance(n, str) and f in (CLARO, OSCURO)}
                   if isinstance(crudos, dict) else {})
        return cls(medidas, fijados)

    def fondo(self, nombre: str | None) -> str:
        """El papel del activo. Un activo que no está en la tabla va al
        claro: es el que el panel usaba antes, así que no saber nunca
        empeora lo que ya había."""
        if not nombre:
            return CLARO
        if nombre in self._fijados:
            return self._fijados[nombre]
        m = self._m.get(nombre)
        return fondo_de(m) if m else CLARO

    def en_oscuro(self, nombre: str | None) -> str:
        """Sobre qué papel va este archivo en el TEMA OSCURO: `tema` (el papel del tema,
        casi negro: el archivo se lee ahí) o `claro` (conserva su papel claro, porque
        ahí no se lee). Un archivo sin medida va en `claro`: es el que se ve siempre."""
        m = self._m.get(nombre) if nombre else None
        return TEMA if m is not None and m.tinta and m.noche >= TINTA_MINIMA_NOCHE else CLARO

    def medida(self, nombre: str) -> Medida | None:
        return self._m.get(nombre)

    def __len__(self) -> int:
        return len(self._m)

    def oscuros(self) -> set[str]:
        return {n for n in self._m if self.fondo(n) == OSCURO}


def medir_directorio(directorio: str | Path) -> dict[str, Medida]:
    """Mide todos los PNG de un directorio. Es el paso lento y reproducible."""
    return {p.name: medir(p) for p in sorted(Path(directorio).glob("*.png"))}


def fijados_del_manifiesto(ruta: str | Path = MANIFIESTO) -> dict[str, str]:
    """`{nombre de archivo: papel}` de las filas del YAML que declaran
    `fondo`. Falla fuerte (ValueError) si un `fondo` no es `claro`/`oscuro`
    o no tiene archivo que pintar: esto corre al generar, no al servir."""
    import yaml

    crudo = yaml.safe_load(Path(ruta).read_text(encoding="utf-8")) or {}
    filas = crudo.get("logos") if isinstance(crudo, dict) else crudo
    fijados: dict[str, str] = {}
    for f in filas or []:
        if not isinstance(f, dict) or "fondo" not in f:
            continue
        bid, fondo, archivo = f.get("brand_id"), f.get("fondo"), f.get("archivo")
        if fondo not in (CLARO, OSCURO):
            raise ValueError(f"{bid}: fondo debe ser «{CLARO}» u «{OSCURO}», no {fondo!r}")
        if not isinstance(archivo, str) or not archivo:
            raise ValueError(f"{bid}: declara fondo pero no tiene archivo")
        fijados[Path(archivo).name] = fondo
    return dict(sorted(fijados.items()))


def medidas_guardadas(ruta: str | Path) -> dict[str, dict]:
    """Las filas `activos` de una tabla ya escrita, tal cual. Sin tabla, nada."""
    try:
        crudo = json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return {}
    filas = crudo.get("activos") if isinstance(crudo, dict) else None
    return {n: m for n, m in filas.items() if isinstance(m, dict)} if isinstance(filas, dict) else {}


def escribir_tabla(directorio: str | Path, destino: str | Path | None = None,
                   fijados: dict[str, str] | None = None,
                   conservar_ausentes: bool = False) -> int:
    """Regenera la tabla desde los activos. Devuelve cuántos midió.

    Con `conservar_ausentes`, las medidas que la tabla ya tenía de archivos
    que no están en `directorio` se conservan; las de los presentes se
    recalculan. Es para una instalación con una parte de los logos (los de un
    paquete): sin la opción, la tabla queda solo con los archivos presentes y
    pierde las medidas del resto."""
    destino = Path(destino) if destino is not None else TABLA
    medidas = medir_directorio(directorio)
    nuevas = {n: {"tinta": m.tinta, "claro": round(m.claro, 4),
                  "oscuro": round(m.oscuro, 4),
                  "blanco": round(m.blanco, 4),
                  "noche": round(m.noche, 4)}
              for n, m in medidas.items()}
    # La tabla local (`TABLA_LOCAL`) que todavía no existe parte de las
    # medidas de la versionada: si no, conservar las ausentes no conservaría
    # ninguna. Cualquier otro destino nuevo parte vacío.
    if destino.is_file():
        previas = medidas_guardadas(destino)
    elif destino.resolve() == TABLA_LOCAL:
        previas = medidas_guardadas(TABLA)
    else:
        previas = {}
    activos = ({**previas, **nuevas} if conservar_ausentes else nuevas)
    destino.write_text(json.dumps({
        "_": ("Generado por `python segunlaia/api/panel/tinta_de_logo.py "
              "<dir-de-activos>`. Son MEDIDAS, no veredictos: el fondo se "
              "decide al leer, con los umbrales de tinta_de_logo.py. "
              "`fijados` sale del campo `fondo` de data/brand_logos.yaml y "
              "gana sobre la medida. No se edita a mano."),
        "contraste_minimo": CONTRASTE_MINIMO,
        "alfa_minima": ALFA_MINIMA,
        "fondo_claro": "#%02x%02x%02x" % FONDO_CLARO,
        "fondo_oscuro": "#%02x%02x%02x" % FONDO_OSCURO,
        "fondo_noche": "#%02x%02x%02x" % FONDO_NOCHE,
        "tinta_minima_noche": TINTA_MINIMA_NOCHE,
        "luminancia_casi_blanca": LUMINANCIA_CASI_BLANCA,
        "activos": dict(sorted(activos.items())),
        "fijados": dict(sorted((fijados or {}).items())),
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return len(medidas)


def main(argv: list[str] | None = None) -> int:
    """Regenera la tabla. Se ejecuta como archivo
    (`python segunlaia/api/panel/tinta_de_logo.py assets/logos`): así no
    importa el paquete del panel ni FastAPI, y basta con pyyaml."""
    import argparse

    ap = argparse.ArgumentParser(
        prog="tinta_de_logo.py",
        description="Mide los PNG de logos y regenera la tabla de papeles del panel.")
    ap.add_argument("directorio", nargs="?", default="assets/logos",
                    help="carpeta de los activos (por omisión assets/logos)")
    ap.add_argument("--conservar-ausentes", action="store_true",
                    help="conservar las medidas de los archivos que no están en la carpeta")
    ap.add_argument("--tabla", type=Path, default=TABLA,
                    help="la tabla que se escribe (por omisión fondo_de_logo.json del panel; "
                         "assets/fondo_de_logo.json deja la versionada intacta y el panel la lee primero)")
    a = ap.parse_args(argv)
    cuantos = escribir_tabla(a.directorio, a.tabla, fijados=fijados_del_manifiesto(),
                             conservar_ausentes=a.conservar_ausentes)
    tabla = FondosDeLogo.desde_json(a.tabla)
    print(f"{cuantos} activos medidos desde {a.directorio!r} → {a.tabla} "
          f"({len(tabla)} en la tabla)")
    print(f"{len(tabla.oscuros())} van a papel oscuro con "
          f"TINTA_MINIMA_LEGIBLE={TINTA_MINIMA_LEGIBLE}")
    return 0


if __name__ == "__main__":  # pragma: no cover - herramienta de regeneración
    import sys

    sys.exit(main())
