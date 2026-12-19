"""El logo de cada marca, y sobre todo el monograma cuando no hay.

El contrato con el dominio de logos dice que va a haber marcas con
`confianza: ninguna` y sin archivo. Esta suite defiende que eso sea un
camino normal y no un error: el panel tiene que funcionar **sin el archivo
presente**, que es además el estado en que se escribió este módulo.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from segunlaia.api.panel.logos import CatalogoLogos, color, iniciales


def test_sin_archivo_el_catalogo_funciona_igual(tmp_path) -> None:
    """El caso del día uno: `data/brand_logos.yaml` no existe todavía."""
    c = CatalogoLogos.desde_yaml(tmp_path / "no-existe.yaml")
    d = c.para("bci", "BCI")
    assert d["archivo"] is None
    assert d["iniciales"] == "BC"
    assert d["color"].startswith("#")


def test_un_yaml_invalido_no_tumba_el_panel(tmp_path) -> None:
    """El otro dominio puede estar reescribiendo el archivo justo ahora."""
    mal = tmp_path / "brand_logos.yaml"
    mal.write_text("logos:\n  - brand_id: bci\n    archivo: [roto\n", encoding="utf-8")
    c = CatalogoLogos.desde_yaml(mal)
    assert c.para("bci", "BCI")["archivo"] is None


def test_un_archivo_declarado_que_no_esta_en_disco_cae_al_monograma(tmp_path) -> None:
    """Se comprueba, no se cree: el YAML puede ir por delante del disco."""
    y = tmp_path / "brand_logos.yaml"
    y.write_text(
        "logos:\n  - brand_id: bci\n    archivo: bci.svg\n    confianza: alta\n",
        encoding="utf-8",
    )
    c = CatalogoLogos.desde_yaml(y, raiz_archivos=tmp_path)
    assert c.para("bci", "BCI")["archivo"] is None, (
        "Declarar el archivo en el YAML no alcanza: si no está en disco, el "
        "navegador mostraría una imagen rota."
    )


def test_con_el_archivo_presente_si_se_usa(tmp_path) -> None:
    """La contraparte del test anterior: no vale devolver siempre None."""
    y = tmp_path / "brand_logos.yaml"
    y.write_text(
        "logos:\n  - brand_id: bci\n    archivo: bci.svg\n    confianza: alta\n",
        encoding="utf-8",
    )
    (tmp_path / "bci.svg").write_text("<svg/>", encoding="utf-8")
    c = CatalogoLogos.desde_yaml(y, raiz_archivos=tmp_path)
    assert c.para("bci", "BCI")["archivo"] == "bci.svg"


def test_confianza_ninguna_va_al_monograma_aunque_declare_archivo(tmp_path) -> None:
    """`ninguna` es un resultado esperado del otro dominio, no un fallo."""
    y = tmp_path / "brand_logos.yaml"
    y.write_text(
        "logos:\n  - brand_id: x\n    archivo: x.svg\n    confianza: ninguna\n",
        encoding="utf-8",
    )
    (tmp_path / "x.svg").write_text("<svg/>", encoding="utf-8")
    c = CatalogoLogos.desde_yaml(y, raiz_archivos=tmp_path)
    assert c.para("x", "Equis")["archivo"] is None


def test_las_iniciales_saltan_las_palabras_que_no_identifican() -> None:
    """«Mutual de Seguridad» es MS y no MD: el `de` no identifica nada."""
    assert iniciales("Mutual de Seguridad") == "MS"
    assert iniciales("Banco de Chile") == "BC"


def test_una_sola_palabra_da_dos_letras() -> None:
    """Para que el cuadro no quede con una letra suelta flotando."""
    assert iniciales("Entel") == "EN"


def test_las_iniciales_no_traen_acentos() -> None:
    """La letra tiene que entrar en el cuadro sin romper la línea base."""
    assert iniciales("Ñuble Óptica") == "NO"


def test_un_nombre_vacio_no_revienta() -> None:
    assert iniciales("") == "?"


def test_el_color_es_estable_para_la_misma_marca() -> None:
    """Derivado y no aleatorio: el lector reconoce la marca entre vistas
    aunque nunca haya tenido logo."""
    assert color("bci") == color("bci")


def test_marcas_distintas_no_comparten_todas_el_mismo_color() -> None:
    """Contraparte: un color constante para todas sería igual de estable y
    completamente inútil."""
    muestras = {color(f"marca-{i}") for i in range(40)}
    assert len(muestras) > 1


def test_el_monograma_viaja_aunque_haya_imagen(tmp_path) -> None:
    """Si el archivo no carga en el navegador, el fallback ya está en la
    página y no hay que ir a buscarlo."""
    y = tmp_path / "brand_logos.yaml"
    y.write_text(
        "logos:\n  - brand_id: bci\n    archivo: bci.svg\n    confianza: alta\n",
        encoding="utf-8",
    )
    (tmp_path / "bci.svg").write_text("<svg/>", encoding="utf-8")
    d = CatalogoLogos.desde_yaml(y, raiz_archivos=tmp_path).para("bci", "BCI")
    assert d["archivo"] == "bci.svg"
    assert d["iniciales"] and d["color"]


# ── El nivel `estimada` y la marca de «sin confirmar» ─────────────────────


def _yaml(tmp_path, brand_id="x", **campos) -> CatalogoLogos:
    import yaml as _y

    fila = {"brand_id": brand_id, **campos}
    y = tmp_path / "brand_logos.yaml"
    y.write_text(_y.safe_dump({"logos": [fila]}), encoding="utf-8")
    if campos.get("archivo"):
        destino = tmp_path / Path(campos["archivo"]).name
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(b"\x89PNG")
    return CatalogoLogos.desde_yaml(y, raiz_archivos=tmp_path)


def test_un_logo_estimado_se_muestra_pero_marcado() -> None:
    """Un logo estimado es la mejor estimación disponible y se ve que es
    estimado. O sea que se muestra —no cae al monograma— pero
    no se dibuja igual que uno verificado."""
    from segunlaia.api.panel.logos import Logo

    lg = Logo("x", "x.png", fuente=None, confianza="estimada")
    assert lg.hay_imagen is True
    assert lg.provisorio is True


def test_un_logo_verificado_no_se_marca() -> None:
    """La contraparte: si todo saliera marcado, la marca no diría nada."""
    from segunlaia.api.panel.logos import Logo

    lg = Logo("x", "x.png", fuente=None, confianza="alta")
    assert lg.hay_imagen is True
    assert lg.provisorio is False


def test_un_logo_de_confianza_media_tambien_se_marca(tmp_path) -> None:
    """Su nota dice cosas como «activo de baja resolución» o «isotipo en vez
    del logotipo»: es la marca correcta con un activo discutible, y eso el
    lector lo tiene que poder ver."""
    d = _yaml(tmp_path, archivo="assets/logos/x.png", confianza="media",
              nota="activo de baja resolucion").para("x", "Equis")
    assert d["provisorio"] is True
    assert d["motivo"] == "activo de baja resolucion"


def test_el_motivo_se_acepta_como_motivo_o_como_nota(tmp_path) -> None:
    """`motivo` es el nombre del contrato y `nota` el que usa el archivo
    entregado. El panel no puede quedarse sin la razón porque cambió una
    llave."""
    por_motivo = _yaml(tmp_path, archivo="assets/logos/x.png",
                       confianza="estimada", motivo="dominio caducado")
    assert por_motivo.para("x", "Equis")["motivo"] == "dominio caducado"


def test_el_motivo_no_llega_con_markdown_crudo(tmp_path) -> None:
    """Va a un `title=`, que no renderiza etiquetas: un `**` del contrato se
    vería con los asteriscos a la vista."""
    d = _yaml(tmp_path, archivo="assets/logos/x.png", confianza="estimada",
              motivo="logo del **grupo controlador**").para("x", "Equis")
    assert "**" not in d["motivo"]
    assert d["motivo"] == "logo del grupo controlador"


def test_un_logo_no_confirmado_no_se_marca_si_no_hay_imagen() -> None:
    """Sin archivo se dibuja el monograma, y un monograma no es un logo sin
    confirmar: es la ausencia de logo, que es otra cosa."""
    from segunlaia.api.panel.logos import Logo

    assert Logo("x", None, fuente=None, confianza="estimada").provisorio is False


def test_el_archivo_puede_venir_como_ruta_desde_la_raiz(tmp_path) -> None:
    """El archivo entregado trae `assets/logos/x.png`, no `x.png`.

    Concatenarlo a ciegas contra la raíz daría
    `assets/logos/assets/logos/x.png` y las 339 marcas con logo caerían al
    monograma **sin que nada se queje**, porque el fallback es silencioso
    por diseño. Este es el error que no se vería.
    """
    d = _yaml(tmp_path, archivo="assets/logos/x.png", confianza="alta")
    assert d.para("x", "Equis")["archivo"] == "x.png"


def test_el_archivo_publico_es_el_basename_y_no_la_ruta(tmp_path) -> None:
    """El front pide `/static/logos/<nombre>` y el servidor decide de qué
    directorio sale, así que la ruta en disco puede cambiar sin tocar el
    front ni la URL."""
    d = _yaml(tmp_path, archivo="assets/logos/x.png", confianza="alta")
    assert "/" not in d.para("x", "Equis")["archivo"]


def test_la_cobertura_cuenta_los_provisorios(tmp_path) -> None:
    c = _yaml(tmp_path, archivo="assets/logos/x.png", confianza="estimada")
    assert c.cobertura()["provisorios"] == 1
    assert c.cobertura()["con_imagen"] == 1


# ── Sobre qué papel va el activo ──────────────────────────────────────────
#
# El panel pinta el tile sobre papel claro. Un grupo grande de los activos
# son variantes de logotipo BLANCO para fondos oscuros y ahí no se ven. Cuál
# necesita papel oscuro lo mide `tinta_de_logo` una vez por archivo; este
# módulo sólo lo publica, y lo publica SIEMPRE para que el front no tenga
# que distinguir «no aplica» de «no sé».


def _catalogo_con_fondos(archivo, fondos):
    from segunlaia.api.panel.logos import CatalogoLogos, Logo

    return CatalogoLogos({"m": Logo("m", archivo, None, "alta")}, fondos)


def test_el_payload_dice_sobre_que_papel_va_el_logo() -> None:
    from segunlaia.api.panel.tinta_de_logo import FondosDeLogo, Medida

    fondos = FondosDeLogo({
        "blanco.png": Medida(100, 0.0, 0.95),
        "oscuro.png": Medida(100, 0.95, 0.10),
    })
    assert _catalogo_con_fondos("assets/logos/blanco.png", fondos) \
        .para("m", "M")["fondo"] == "oscuro"
    assert _catalogo_con_fondos("assets/logos/oscuro.png", fondos) \
        .para("m", "M")["fondo"] == "claro"


def test_el_monograma_va_siempre_en_papel_claro() -> None:
    """Sin activo la pregunta no aplica: el monograma trae su propio color
    de fondo. Pero el campo viaja igual, con un valor estable."""
    from segunlaia.api.panel.logos import CatalogoLogos, Logo
    from segunlaia.api.panel.tinta_de_logo import FondosDeLogo

    c = CatalogoLogos({"m": Logo("m", None, None, "ninguna")},
                      FondosDeLogo({}))
    p = c.para("m", "Marca")
    assert p["archivo"] is None
    assert p["fondo"] == "claro"


def test_un_activo_sin_medida_va_al_papel_claro() -> None:
    """El peor caso tiene que ser el comportamiento de antes de esta tanda,
    no un tile roto: un activo recién llegado que nadie midió se pinta como
    se pintaba todo hasta ahora."""
    from segunlaia.api.panel.tinta_de_logo import FondosDeLogo

    c = _catalogo_con_fondos("assets/logos/recien-llegado.png", FondosDeLogo({}))
    assert c.para("m", "M")["fondo"] == "claro"


def test_el_fondo_se_decide_por_ACTIVO_y_no_por_marca(tmp_path) -> None:
    """Dos marcas distintas que compartieran el mismo archivo tienen que
    recibir el mismo papel: lo que se mide es la tinta del archivo."""
    from segunlaia.api.panel.logos import CatalogoLogos, Logo
    from segunlaia.api.panel.tinta_de_logo import FondosDeLogo, Medida

    fondos = FondosDeLogo({"x.png": Medida(100, 0.0, 0.95)})
    c = CatalogoLogos({
        "a": Logo("a", "assets/logos/x.png", None, "alta"),
        "b": Logo("b", "otra/ruta/x.png", None, "alta"),
    }, fondos)
    assert c.para("a", "A")["fondo"] == "oscuro"
    assert c.para("b", "B")["fondo"] == "oscuro"


def test_el_catalogo_real_decide_sin_que_le_pasen_la_tabla() -> None:
    """El camino que corre en producción: nadie le inyecta los fondos y la
    tabla generada se lee sola."""
    from segunlaia.api.panel.logos import CatalogoLogos, Logo

    c = CatalogoLogos({
        "a": Logo("a", "assets/logos/arauco.oscuro.png", None, "alta"),
        "b": Logo("b", "assets/logos/udp.png", None, "alta"),
    })
    assert c.para("a", "Arauco")["fondo"] == "oscuro"
    assert c.para("b", "UDP")["fondo"] == "claro"
