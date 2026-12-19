"""La medida que decide sobre qué papel va cada activo de logo.

**Qué se prueba acá y qué no.** Acá se prueba la MEDIDA y el VEREDICTO
sobre los archivos de verdad. Que el navegador pinte el resultado y que el
logotipo se lea sobre el papel en que quedó se prueba en
`test_pintura_del_panel.py`, que mira la pantalla: una medida correcta con
una cascada rota da un panel roto igual.

**Por qué se vuelve a medir el activo en vez de confiar en la tabla.** La
tabla está generada y commiteada, así que puede quedar vieja sin que nada
se queje —un activo reexportado la deja mintiendo— y un test que sólo la
lea daría verde contra la mentira. Por eso hay un test que mide de nuevo
desde `assets/logos/` y compara. Es lo que hace reproducible el número, que
es justo lo que faltaba cuando la medida dependía de un paquete que el
intérprete del proyecto no tiene.
"""
from __future__ import annotations

import json
import struct
import zlib
from pathlib import Path

import pytest

from segunlaia.api.panel.tinta_de_logo import (
    ALFA_MINIMA,
    CLARO,
    CONTRASTE_MINIMO,
    FONDO_CLARO,
    FONDO_OSCURO,
    OSCURO,
    TABLA,
    TINTA_MINIMA_LEGIBLE,
    TINTA_RESCATADA,
    FondosDeLogo,
    Medida,
    contraste,
    decodificar_rgba,
    fondo_de,
    leer_rgba,
    luminancia,
    medir,
)

RAIZ = Path(__file__).resolve().parents[3]
LOGOS = RAIZ / "assets" / "logos"
CSS = RAIZ / "segunlaia" / "api" / "panel" / "static" / "styles.css"

# Los testigos: activos reales, con la cifra que el equipo midió aparte. Son pocos
# a propósito —medir los 375 en cada corrida cuesta 15 segundos— y cubren
# los dos extremos y el medio.
#
#   arauco  94,5 % de tinta casi blanca   → el caso que no se veía
#   aquachile 49,8 %                      → intermedio: letras blancas finas
#   udp      0,0 %                        → control negativo
#   ust      5,4 %                        → control negativo con plato propio
#
# Cambios del 2026-10-20: `falabella.png` era un JPG con recuadro blanco
# opaco (el «marco negro»), no tinta blanca; `uc`, `udec` y `usach`
# pasaron a su versión oficial para fondo claro. Los reemplazan activos de
# tinta blanca sobre transparente de verdad: `under-armour-chile`, `gtd`,
# `teck-quebrada-blanca` y, como intermedio en lugar de `uc` (50,9 %),
# `aquachile` (49,8 %, letras finas cuyo borde difuminado no es tinta).
BLANCOS = ("arauco.oscuro.png", "aquachile.oscuro.png", "under-armour-chile.oscuro.png", "gtd.oscuro.png",
           "teck-quebrada-blanca.oscuro.png")
OSCUROS = ("udp.png", "udla.png", "ust.png")


def _png(pixeles: list[tuple[int, int, int, int]], ancho: int, alto: int) -> bytes:
    """Un PNG RGBA de verdad, armado a mano.

    Hace falta para el caso que el corpus NO tiene: un activo de tinta
    negra sobre transparente. Inventar el archivo es correcto acá porque lo
    que se prueba es la regla, no el activo.
    """
    cruda = bytearray()
    for y in range(alto):
        cruda.append(0)  # filtro None
        for x in range(ancho):
            cruda += bytes(pixeles[y * ancho + x])

    def trozo(tag: bytes, cuerpo: bytes) -> bytes:
        return (struct.pack(">I", len(cuerpo)) + tag + cuerpo
                + struct.pack(">I", zlib.crc32(tag + cuerpo) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\x0a"
            + trozo(b"IHDR", struct.pack(">IIBBBBB", ancho, alto, 8, 6, 0, 0, 0))
            + trozo(b"IDAT", zlib.compress(bytes(cruda)))
            + trozo(b"IEND", b""))


# ── El decodificador ──────────────────────────────────────────────────────


class TestElPngSeDecodificaSinPIL:
    """El intérprete del proyecto no tiene PIL. Una medida que sólo se puede
    reproducir con un paquete que el proyecto no instala no es
    reproducible."""

    def test_un_png_armado_a_mano_vuelve_igual(self) -> None:
        px = [(255, 0, 0, 255), (0, 255, 0, 128),
              (0, 0, 255, 0), (10, 20, 30, 255)]
        ancho, alto, crudo = decodificar_rgba(_png(px, 2, 2))
        assert (ancho, alto) == (2, 2)
        assert [tuple(crudo[i:i + 4]) for i in range(0, 16, 4)] == px

    def test_los_activos_reales_son_512x256(self) -> None:
        """El control: si el decodificador devolviera basura, todo lo demás
        mediría basura sin quejarse."""
        for nombre in BLANCOS + OSCUROS:
            ancho, alto, px = leer_rgba(LOGOS / nombre)
            assert (ancho, alto) == (512, 256), f"{nombre}: {ancho}×{alto}"
            assert len(px) == 512 * 256 * 4

    def test_coincide_con_pillow_cuando_pillow_esta(self) -> None:
        """La verificación cruzada, cuando se puede. No es el camino normal
        —el `.venv` del proyecto no tiene PIL— pero donde esté, el
        decodificador propio tiene que dar exactamente lo mismo."""
        pil = pytest.importorskip("PIL.Image",
                                  reason="PIL no está en este intérprete")
        for nombre in BLANCOS + OSCUROS:
            _, _, mio = leer_rgba(LOGOS / nombre)
            suyo = pil.open(LOGOS / nombre).convert("RGBA").tobytes()
            assert mio == suyo, f"{nombre}: el decodificador propio difiere"

    def test_un_archivo_que_no_es_png_se_queja(self) -> None:
        with pytest.raises(ValueError):
            decodificar_rgba(b"no soy un png")


# ── La medida ─────────────────────────────────────────────────────────────


class TestLaMedidaDiceCuantaTintaSeLeeSobreCadaPapel:
    def test_el_blanco_sobre_papel_claro_no_se_lee(self) -> None:
        """El defecto, en una cifra. `arauco.oscuro.png` es 94,5 % tinta casi
        blanca: sobre `#f6f7f9` no contrasta NADA."""
        for nombre in BLANCOS:
            m = medir(LOGOS / nombre)
            assert m.tinta > 0, f"{nombre}: no se contó tinta"
            assert m.claro < 0.05, (
                f"{nombre}: {m.claro:.1%} de su tinta se leería sobre el "
                "papel claro; se esperaba que no se leyera nada")
            assert m.oscuro > 0.70, (
                f"{nombre}: el papel oscuro sólo rescata {m.oscuro:.1%}")

    def test_la_tinta_oscura_se_lee_sobre_papel_claro(self) -> None:
        """El control negativo de la medida: si TODO diera ilegible sobre
        claro, el test de arriba no probaría nada."""
        for nombre in OSCUROS:
            m = medir(LOGOS / nombre)
            assert m.claro > 0.70, (
                f"{nombre}: sólo {m.claro:.1%} de su tinta se lee sobre el "
                "papel claro, y es un activo que hoy se ve bien")

    def test_el_borde_difuminado_no_cuenta_como_tinta(self) -> None:
        """Sin el corte de alfa, el halo transparente de cada letra pesa
        tanto como la letra y la fracción deja de querer decir nada."""
        casi_transparente = [(0, 0, 0, ALFA_MINIMA)] * 4
        assert medir_bytes(_png(casi_transparente, 2, 2)).tinta == 0
        opaco = [(0, 0, 0, ALFA_MINIMA + 1)] * 4
        assert medir_bytes(_png(opaco, 2, 2)).tinta == 4

    def test_un_activo_totalmente_transparente_no_divide_por_cero(self) -> None:
        m = medir_bytes(_png([(0, 0, 0, 0)] * 4, 2, 2))
        assert m == Medida(0, 0.0, 0.0)
        assert fondo_de(m) == CLARO


def medir_bytes(datos: bytes, tmp: list = []) -> Medida:  # noqa: B006
    """`medir` sobre bytes, escribiendo un archivo temporal."""
    import tempfile

    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as f:
        f.write(datos)
        ruta = f.name
    try:
        return medir(ruta)
    finally:
        Path(ruta).unlink(missing_ok=True)


# ── El veredicto ──────────────────────────────────────────────────────────


class TestElVeredictoSaleDeUnUmbralQueSeMueveEnUnaLinea:
    def test_justo_por_debajo_del_umbral_va_al_papel_oscuro(self) -> None:
        m = Medida(1000, TINTA_MINIMA_LEGIBLE - 0.01, 0.95)
        assert fondo_de(m) == OSCURO

    def test_justo_en_el_umbral_se_queda_en_el_claro(self) -> None:
        """El borde es cerrado por arriba a propósito: en duda, no se toca.
        Cambiar el papel de un activo que ya se leía es una regresión y
        dejarlo donde está no lo es."""
        m = Medida(1000, TINTA_MINIMA_LEGIBLE, 0.95)
        assert fondo_de(m) == CLARO

    def test_la_guarda_protege_a_la_tinta_que_el_oscuro_no_rescata(self) -> None:
        """La red de seguridad, con un activo SINTÉTICO.

        Los 375 activos de hoy no tienen el caso —todo lo que se pierde en
        el papel claro se recupera en el oscuro—, así que este test no
        «nace verde por casualidad»: nace verde porque cubre un caso que el
        corpus todavía no trae y que la regla igual tiene que manejar. Sin
        la guarda, un activo de tinta negra sobre transparente terminaría en
        el papel oscuro y desaparecería.
        """
        m = Medida(1000, TINTA_MINIMA_LEGIBLE - 0.01, TINTA_RESCATADA - 0.01)
        assert fondo_de(m) == CLARO, (
            "un activo que el papel oscuro no rescata no puede mudarse a él")

    def test_un_activo_de_tinta_negra_sintetico_se_queda_en_el_claro(self) -> None:
        """La misma guarda, pero medida de punta a punta sobre un PNG real:
        tinta negra opaca sobre transparente, que es el activo que rompería
        si el panel oscureciera el tile para todos."""
        negro = [(0, 0, 0, 255)] * 16
        m = medir_bytes(_png(negro, 4, 4))
        assert m.claro > 0.95 and m.oscuro < 0.05
        assert fondo_de(m) == CLARO

    def test_los_testigos_caen_donde_corresponde(self) -> None:
        for nombre in BLANCOS:
            assert fondo_de(medir(LOGOS / nombre)) == OSCURO, nombre
        for nombre in OSCUROS:
            assert fondo_de(medir(LOGOS / nombre)) == CLARO, nombre


# ── La tabla generada ─────────────────────────────────────────────────────


class TestLaTablaEsReproducibleYCubreElUniverso:
    def test_la_tabla_tiene_una_fila_por_activo(self) -> None:
        tabla = FondosDeLogo.desde_json()
        activos = {p.name for p in LOGOS.glob("*.png")}
        faltan = activos - set(tabla._m)
        assert not faltan, (
            f"{len(faltan)} activos no están en la tabla y saldrían en papel "
            f"claro sin que nadie se queje: {sorted(faltan)[:5]}")

    def test_la_tabla_coincide_con_volver_a_medir_el_archivo(self) -> None:
        """Contra una tabla vieja. Si alguien reexporta un activo y no
        regenera, la tabla miente y este test lo dice."""
        tabla = FondosDeLogo.desde_json()
        for nombre in BLANCOS + OSCUROS:
            guardada = tabla.medida(nombre)
            assert guardada is not None, f"{nombre} no está en la tabla"
            de_nuevo = medir(LOGOS / nombre)
            assert guardada.tinta == de_nuevo.tinta, nombre
            assert abs(guardada.claro - de_nuevo.claro) < 1e-3, (
                f"{nombre}: la tabla dice {guardada.claro:.4f} y el archivo "
                f"mide {de_nuevo.claro:.4f}. Regenera la tabla con "
                "`python -m segunlaia.api.panel.tinta_de_logo assets/logos`")
            assert abs(guardada.oscuro - de_nuevo.oscuro) < 1e-3, nombre

    def test_la_tabla_guarda_medidas_y_no_veredictos(self) -> None:
        """Lo que hace que mover el umbral sea una línea: el archivo no
        trae «claro»/«oscuro», trae las dos fracciones. Cambiar el umbral no
        obliga a volver a medir los 375 archivos."""
        crudo = json.loads(TABLA.read_text(encoding="utf-8"))
        una = next(iter(crudo["activos"].values()))
        assert set(una) == {"tinta", "claro", "oscuro", "blanco", "noche"}, una
        # Lo que importa: son NÚMEROS, no el veredicto ya tomado. Si el
        # archivo guardara "claro"/"oscuro", mover el umbral obligaría a
        # volver a medir los 375 activos.
        assert all(isinstance(v, (int, float)) for v in una.values()), una
        assert CLARO not in crudo["activos"] and OSCURO not in crudo["activos"]

    def test_los_papeles_de_la_tabla_son_los_del_css(self) -> None:
        """El acoplamiento real del arreglo: la medida supone dos colores y
        el navegador pinta otros dos. Si alguien cambia `--papel-logo-oscuro`
        y no regenera, la tabla queda decidiendo sobre un papel que ya no
        existe."""
        css = CSS.read_text(encoding="utf-8")
        import re

        def var(nombre: str) -> tuple[int, int, int]:
            m = re.search(rf"{nombre}:\s*#([0-9a-fA-F]{{6}})", css)
            assert m, f"falta {nombre} en styles.css"
            h = m.group(1)
            return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))

        assert var("--papel-2") == FONDO_CLARO
        assert var("--papel-logo-oscuro") == FONDO_OSCURO

    def test_toda_tinta_casi_blanca_se_pinta_sobre_un_papel_en_que_se_lee(self) -> None:
        """La propiedad de la que salió el encargo, verificada de punta a punta.

        El equipo contó 69 activos con más del 70 % de su tinta en luminancia
        Rec.709 > 225 y alfa > 32. Hoy cada marca tiene dos versiones: la blanca que
        publicaba la marca quedó como `{id}.oscuro.png` (se pinta en el tema oscuro sobre el papel
        del tema) y la clara salió de recolorearla. Un activo de tinta casi blanca que NO es
        `.oscuro.png` solo puede existir si no tiene versión clara, y entonces tiene que seguir
        en papel oscuro: si no, sería invisible. La cifra se cuenta sobre la tabla y no volviendo a
        abrir los archivos (medir todo el corpus son 30 segundos por corrida).
        """
        tabla = FondosDeLogo.desde_json()
        oscuros = tabla.oscuros()
        casi_blancos = {n for n in tabla._m if tabla._m[n].blanco > 0.70}
        propias = {n for n in casi_blancos if n.endswith(".oscuro.png")}
        assert len(propias) >= 60, "las variantes blancas que publicaban las marcas ya no son versión oscura"
        sueltos = casi_blancos - propias
        invisibles = sueltos - oscuros
        assert not invisibles, (
            f"{len(invisibles)} activos de tinta blanca sin versión clara quedarían en papel claro, "
            f"o sea invisibles: {sorted(invisibles)}")

    def test_hay_muchos_mas_en_papel_claro_que_en_oscuro(self) -> None:
        """El control de cordura del umbral. Si una regresión del umbral
        mandara media tabla al papel oscuro, los 288 de tinta oscura se
        romperían en silencio: ningún test de un activo suelto lo vería."""
        tabla = FondosDeLogo.desde_json()
        oscuros = len(tabla.oscuros())
        assert oscuros < len(tabla) / 3, (
            f"{oscuros} de {len(tabla)} activos irían a papel oscuro: el "
            "umbral se fue de rango y la mayoría de tinta oscura corre riesgo")


# ── Se consume defensivamente, igual que el catálogo de logos ─────────────


class TestLaTablaNuncaPuedeTumbarElPanel:
    """El logo es decoración y el dato es el ranking. Ninguna forma de
    archivo roto puede voltear el panel, y el peor caso —no saber— tiene que
    dar exactamente lo que el panel hacía antes de esta tanda: papel claro.
    """

    @pytest.mark.parametrize("contenido", [
        None,                      # el archivo no existe
        "",                        # vacío
        "{",                       # JSON a medio escribir
        "[]",                      # JSON válido con otra forma
        '{"activos": "no es un dict"}',
        '{"activos": {"x.png": {"claro": "no es un número"}}}',
        '{"activos": {"x.png": {}}}',
    ])
    def test_un_archivo_roto_deja_todo_en_papel_claro(
        self, tmp_path: Path, contenido: str | None
    ) -> None:
        ruta = tmp_path / "fondo.json"
        if contenido is not None:
            ruta.write_text(contenido, encoding="utf-8")
        tabla = FondosDeLogo.desde_json(ruta)
        assert tabla.fondo("x.png") == CLARO
        assert tabla.fondo("cualquiera.png") == CLARO

    def test_una_fila_rota_no_se_lleva_a_las_sanas(self, tmp_path: Path) -> None:
        ruta = tmp_path / "fondo.json"
        ruta.write_text(json.dumps({"activos": {
            "rota.png": {"tinta": "x"},
            "sana.png": {"tinta": 100, "claro": 0.0, "oscuro": 0.9},
        }}), encoding="utf-8")
        tabla = FondosDeLogo.desde_json(ruta)
        assert tabla.fondo("rota.png") == CLARO
        assert tabla.fondo("sana.png") == OSCURO

    def test_un_activo_que_no_esta_en_la_tabla_va_al_claro(self) -> None:
        assert FondosDeLogo({}).fondo("recien-llegado.png") == CLARO

    def test_sin_nombre_de_archivo_va_al_claro(self) -> None:
        """El monograma: no hay activo, así que la pregunta no aplica."""
        assert FondosDeLogo({}).fondo(None) == CLARO
        assert FondosDeLogo({}).fondo("") == CLARO


# ── Las cuentas de contraste ──────────────────────────────────────────────


class TestLasCuentasDeContraste:
    def test_el_blanco_sobre_el_papel_claro_casi_no_contrasta(self) -> None:
        """La raíz del defecto, en una línea: blanco puro sobre `#f6f7f9`
        da 1,07, y el mínimo para considerarlo legible es 1,8."""
        c = contraste(luminancia(255, 255, 255), luminancia(*FONDO_CLARO))
        assert c < 1.1
        assert c < CONTRASTE_MINIMO

    def test_el_blanco_sobre_el_papel_oscuro_contrasta_de_sobra(self) -> None:
        c = contraste(luminancia(255, 255, 255), luminancia(*FONDO_OSCURO))
        assert c > 14

    def test_el_contraste_es_simetrico(self) -> None:
        a, b = luminancia(255, 255, 255), luminancia(*FONDO_OSCURO)
        assert contraste(a, b) == contraste(b, a)


# ── La tabla de una instalación local ──────────────────────────────────

def test_la_tabla_local_gana_sobre_la_versionada_si_existe(tmp_path, monkeypatch):
    """Medir los logos propios escribe `assets/fondo_de_logo.json`, que no se
    versiona; el panel la lee en lugar de la del repositorio."""
    import segunlaia.api.panel.tinta_de_logo as T

    local = tmp_path / "fondo_de_logo.json"
    monkeypatch.setattr(T, "TABLA_LOCAL", local)
    assert T.tabla_vigente() == T.TABLA
    local.write_text(json.dumps({"activos": {"solo-local.png": {
        "tinta": 0.0, "claro": 9.0, "oscuro": 1.0, "blanco": 0.0, "noche": 0.0}}}))
    assert T.tabla_vigente() == local
    assert "solo-local.png" in FondosDeLogo.desde_json()._m


def test_la_tabla_local_nueva_conserva_las_medidas_de_la_versionada(tmp_path, monkeypatch):
    """Con `--conservar-ausentes` y una tabla local que todavía no existe, las
    medidas de los logos que no se descargaron salen de la versionada. Otro
    destino nuevo parte vacío (`test_tinta_conservar_ausentes`)."""
    import segunlaia.api.panel.tinta_de_logo as T

    logos = tmp_path / "logos"
    logos.mkdir()
    (logos / "nuevo.png").write_bytes(_png([(0, 0, 0, 255)] * 4, 2, 2))
    destino = tmp_path / "fondo_de_logo.json"
    monkeypatch.setattr(T, "TABLA_LOCAL", destino.resolve())
    T.escribir_tabla(logos, destino, conservar_ausentes=True)
    activos = json.loads(destino.read_text())["activos"]
    versionados = json.loads(T.TABLA.read_text())["activos"]
    assert "nuevo.png" in activos
    assert set(versionados) <= set(activos)
