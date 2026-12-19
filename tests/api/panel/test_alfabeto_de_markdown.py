"""El ALFABETO del detector de markdown: que esté completo, y que no sobre.

**Por qué existe este archivo.** `validar_invariante_de_menciones` mete
controles positivos para distinguir «el dato está limpio» de «el detector
está roto». Los controles funcionaban. Lo que nadie había revisado es si el
alfabeto que el detector mira estaba completo — y no lo estaba: la clase de
caracteres no incluía la barra invertida, así que los escapes de markdown
(`Colo\\-Colo`, `Coca\\-Cola`, `Cariola Díez Pérez\\-Cotapos`,
`Freeport\\-McMoRan`, `Ex\\-Ante`) no caían en ella.

Medido contra `mi-proyecto.segunlaia.menciones` el 2026-10-01, sobre el
mismo corte que mira la consulta (`alpha-v1-20260919`, `brand_id IS NOT
NULL`, `level='category'`, `status='ok'`, reactivos 1.1 y 1.3):

| matcher              | veía | con `\\` que no veía |
|----------------------|-----:|---------------------:|
| `alias-v2` (servido) |    0 |                    0 |
| `desc-gpt-6-luna-v1` |    0 |               **12** |
| `alias-v3`           |    9 |                   18 |
| `alias-v4`           |   10 |                   18 |

O sea: el guardia reportaba 0 para un matcher que **está en la tabla hoy** y
que tiene 12. Era la falla contra la que ese control fue escrito, aplicada
al control mismo.

**Las tres cosas que este archivo exige**, y que juntas impiden que el
alfabeto vuelva a quedarse corto sin aviso:

1. Cada carácter del alfabeto ROMPE el render de verdad — no se cree, se
   renderiza y se mira el diagnóstico de `markdown.py`. Esa es la
   justificación de que esté.
2. Cada carácter tiene su control positivo en la consulta, y lo AÍSLA.
   Borrar un carácter del predicado apaga exactamente un control.
3. Los caracteres que el alfabeto deja afuera **no** rompen el render. Esa
   es la justificación de que no estén: un detector que se enciende en cada
   marca con guión deja de leerse.

Ninguna cifra viva se afirma acá. Las menciones reales que se usan son
literales de texto, no conteos.
"""
from __future__ import annotations

import re
from html import unescape

import pytest

from segunlaia.api.panel.markdown import Resaltado, render_con_diagnostico
from segunlaia.api.panel.store import (
    CONTROLES_DE_INVARIANTE,
    SINTAXIS_DE_MARKDOWN,
    BigQueryPanelStore,
)

# Las menciones REALES que el detector viejo no veía, copiadas tal cual de
# `segunlaia.menciones`. Son texto, no cifras: no se despegan del dato.
MENCIONES_QUE_SE_PERDIAN = (
    "Colo\\-Colo",
    "Coca\\-Cola",
    "Cariola Díez Pérez\\-Cotapos",
    "Freeport\\-McMoRan",
    "Ex\\-Ante",
)

# La clase que estaba escrita en la consulta antes de este arreglo. Vive acá
# para poder EXIGIR que el alfabeto nuevo sea estrictamente más ancho, en vez
# de confiar en que alguien se acuerde.
CLASE_VIEJA = r"[*_`\[\]|#]"

# Caracteres que un nombre de marca trae de verdad y que el renderer NO
# interpreta. Están acá para que nadie «cierre el hueco» ensanchando el
# alfabeto hasta que grite con cada marca. El guión es el caso con nombre
# propio: vive adentro de Coca-Cola y Colo-Colo.
NO_SON_SINTAXIS = "-+.!{}:&/,'"


def _caracteres(clase: str) -> list[str]:
    """Los caracteres de una clase `[...]`, con los escapes deshechos."""
    cuerpo = clase[1:-1]
    out: list[str] = []
    i = 0
    while i < len(cuerpo):
        if cuerpo[i] == "\\":
            out.append(cuerpo[i + 1])
            i += 2
        else:
            out.append(cuerpo[i])
            i += 1
    return out


ALFABETO = _caracteres(SINTAXIS_DE_MARKDOWN)
CONTROLES_MARKDOWN = [c for c in CONTROLES_DE_INVARIANTE if c[0] == "markdown"]


def _lo_que_el_render_dibuja(mencion: str, pos: int, fuente: str):
    """`(diagnostico, texto_de_los_mark)` de renderizar esa mención sola.

    El texto sale des-escapado para poder compararlo con la mención tal cual
    está en la tabla: `&amp;` en el HTML es un `&` en la pantalla, y lo que
    se pregunta es qué LEE el usuario.
    """
    html_out, diag = render_con_diagnostico(fuente, [Resaltado(pos, len(mencion))])
    marcas = [
        unescape(m)
        for m in re.findall(r"<mark[^>]*>(.*?)</mark>", html_out, flags=re.S)
    ]
    return diag, marcas


def _el_render_no_la_dibuja_tal_cual(mencion: str, pos: int, fuente: str) -> bool:
    """¿El renderer tiene que HACER algo con esta mención?

    Dos formas, y las dos cuentan:

    1. **No la puede emitir entera** — el diagnóstico se enciende. Era la
       única forma hasta `c661525`, cuando una mención con un `*` adentro
       salía partida en varios `<mark>`.
    2. **La puede emitir entera, pero consumiendo sintaxis adentro** — sale
       UN `<mark>` cuyo texto NO es la mención guardada: `Colo\\-Colo` se
       dibuja `Colo-Colo`. Desde D-panel-2 este es el caso normal, y es
       exactamente igual de buena justificación para que el carácter esté en
       el alfabeto: el detector del dato existe para que nadie tenga que
       adivinar qué menciones el render tiene que tratar distinto.

    La negación de esto es lo que se exige de los caracteres que el alfabeto
    deja AFUERA: un `-` suelto sale entero y con su texto intacto.
    """
    diag, marcas = _lo_que_el_render_dibuja(mencion, pos, fuente)
    return not diag.limpio or marcas != [mencion]


def _sql_de_la_invariante() -> str:
    """El SQL que la consulta manda de verdad, sin tocar BigQuery.

    Se lee del método y no de las constantes a propósito: lo que protege al
    panel es el texto que VIAJA a la tabla. Un predicado correcto en una
    constante que la consulta no usa no protege nada.
    """
    capturado: dict[str, str] = {}

    class _ClienteQueSoloMira:
        def query(self, sql: str, job_config: object = None) -> list:
            capturado["sql"] = sql
            return []

    try:
        BigQueryPanelStore(_ClienteQueSoloMira()).validar_invariante_de_menciones()
    except IndexError:
        pass  # `_q` devolvió cero filas; el SQL ya quedó capturado
    return capturado["sql"]


def _predicado_de_la_consulta() -> str:
    m = re.search(r"REGEXP_CONTAINS\(mencion, r'(.+?)'\)", _sql_de_la_invariante())
    assert m, "La consulta de la invariante ya no trae un REGEXP_CONTAINS sobre `mencion`."
    return m.group(1)


# ── 1. Lo que está, está porque rompe el render ───────────────────────────


@pytest.mark.parametrize("clase,mencion,pos,fuente", CONTROLES_MARKDOWN, ids=[
    f"ctrl-{i}" for i in range(len(CONTROLES_MARKDOWN))
])
def test_cada_control_es_una_rotura_real_del_render(
    clase: str, mencion: str, pos: int, fuente: str
) -> None:
    """Un control tiene que ser un positivo DE VERDAD, no un acierto del regex.

    Si alguien agrega un carácter al alfabeto con un control decorativo —uno
    que el predicado detecta pero que el renderer dibuja tal cual—, el
    alfabeto crece sin motivo y el detector empieza a gritar de más. Acá se
    renderiza y se mira qué hizo el renderer.

    **Qué cambió con D-panel-2, y por qué esto NO es aflojar.** Antes se
    exigía que el control ROMPIERA el render (`not diag.limpio`). Desde que
    el render emite de una pieza las menciones con sintaxis adentro, seis de
    los once controles ya no lo rompen: salen enteros, **con la sintaxis
    consumida**. Exigir que rompan sería exigir que el arreglo no exista.

    Lo que se exige ahora es lo que el alfabeto de verdad significa: que el
    renderer **no pueda dibujar esa mención tal cual**, sea porque no la
    puede emitir entera, sea porque tiene que consumirle sintaxis adentro.
    Ver `_el_render_no_la_dibuja_tal_cual`. La otra mitad —que los
    caracteres de afuera salgan intactos— pasó a exigir las DOS cosas, así
    que las dos mitades siguen siendo complementos exactos.
    """
    assert fuente[pos - 1 : pos - 1 + len(mencion)] == mencion, (
        f"El control {mencion!r} tiene el `pos_char` mal: {pos} no apunta a "
        "su propio texto. Un control con el offset corrido mide otra cosa."
    )
    diag, marcas = _lo_que_el_render_dibuja(mencion, pos, fuente)
    assert _el_render_no_la_dibuja_tal_cual(mencion, pos, fuente), (
        f"El control {mencion!r} sale de una pieza Y con el texto intacto "
        f"({marcas}, {diag}). Entonces su carácter no es sintaxis para este "
        "renderer y no tiene por qué estar en el alfabeto: ensancharlo de "
        "gratis hace que el detector se encienda con menciones que la "
        "pantalla dibuja exactamente como están en la tabla."
    )


def test_cada_caracter_del_alfabeto_tiene_su_control_y_lo_aisla() -> None:
    """Un control por carácter, y cada uno con UN solo carácter del alfabeto.

    Sin el aislamiento la garantía se cae sin avisar: si el control del `]`
    trajera además un `(`, borrar el `]` del predicado no apagaría ningún
    control y la medición seguiría declarándose válida.
    """
    for ch in ALFABETO:
        duenos = [c[1] for c in CONTROLES_MARKDOWN if ch in c[1]]
        assert duenos, (
            f"El alfabeto trae {ch!r} y ningún control positivo lo ejercita. "
            "Toda ampliación del predicado necesita su control: si no, el "
            "cero de al lado no prueba nada sobre ese carácter."
        )
    for _clase, mencion, _pos, _fuente in CONTROLES_MARKDOWN:
        presentes = sorted({c for c in mencion if c in ALFABETO})
        assert len(presentes) == 1, (
            f"El control {mencion!r} trae {presentes} del alfabeto. Tiene que "
            "aislar UN carácter, o quitar ese carácter del predicado no apaga "
            "ningún control."
        )


def test_borrar_cualquier_caracter_del_alfabeto_apaga_un_control() -> None:
    """La mutación, escrita como test: el nervio que conecta las dos cosas.

    Es la propiedad que hace que los controles sirvan de algo. Si un
    carácter se puede borrar del predicado sin que ningún control se apague,
    ese carácter está sin vigilancia — exactamente la situación en la que
    quedó el alfabeto entero antes de este arreglo.
    """
    for ch in ALFABETO:
        mutado = "[" + "".join(
            re.escape(c) for c in ALFABETO if c != ch
        ) + "]"
        apagados = [
            mencion
            for _c, mencion, _p, _f in CONTROLES_MARKDOWN
            if not re.search(mutado, mencion)
        ]
        assert apagados, (
            f"Borrar {ch!r} del predicado no apaga ningún control: ese "
            "carácter no está vigilado por nada."
        )


# ── 2. Lo que NO está, no está porque no rompe el render ──────────────────


@pytest.mark.parametrize("ch", list(NO_SON_SINTAXIS))
def test_los_caracteres_que_el_alfabeto_deja_afuera_no_rompen_el_render(
    ch: str,
) -> None:
    """La otra mitad del «ni más ni menos».

    `- + . ! { } : & / , '` solo son sintaxis precedidos de `\\` —que ya
    está en el alfabeto— o al principio de la línea, donde el marcador queda
    FUERA de la mención. Adentro de una mención son texto, y el render los
    dibuja enteros.
    """
    assert ch not in ALFABETO, (
        f"{ch!r} entró al alfabeto. Antes de dejarlo, hay que mostrar una "
        "mención que el renderer rompa por su culpa."
    )
    mencion = f"Marca{ch}Uno"
    fuente = f"Hoy {mencion} lidera el rubro"
    _html, diag = render_con_diagnostico(
        fuente, [Resaltado(fuente.index(mencion) + 1, len(mencion))]
    )
    assert diag.limpio, (
        f"{ch!r} SÍ rompe el render dentro de una mención ({diag}) y sin "
        "embargo no está en el alfabeto: el detector no lo va a ver."
    )
    # Y la segunda mitad, que es la que vuelve a este test el complemento
    # EXACTO del de arriba desde D-panel-2: no alcanza con que salga de una
    # pieza, tiene que salir con el texto intacto. Un carácter que el render
    # consumiera en silencio saldría «limpio» y aun así la pantalla no
    # diría lo que dice la tabla.
    marcas = [
        unescape(m)
        for m in re.findall(r"<mark[^>]*>(.*?)</mark>", _html, flags=re.S)
    ]
    assert marcas == [mencion], (
        f"{ch!r} no está en el alfabeto y sin embargo el renderer no dibuja "
        f"{mencion!r} tal cual: salió {marcas}. Si el render tiene que "
        "consumirle algo, el detector del dato tiene que poder verlo."
    )


def test_el_guion_de_coca_cola_no_enciende_el_detector() -> None:
    """El caso con nombre propio, y la razón de que el `\\` no se arregle a
    lo bruto.

    89 de las 12.411 menciones de `alias-v2` traen un guión —Coca-Cola,
    Colo-Colo— y ninguna rompe el render. Meter el `-` en el alfabeto para
    «cubrir `\\-`» convertiría el guardia en un detector que se enciende
    siempre, que es lo mismo que uno apagado.
    """
    for mencion in ("Coca-Cola", "Colo-Colo", "Mall Plaza Vespucio-Norte"):
        assert not re.search(SINTAXIS_DE_MARKDOWN, mencion), (
            f"{mencion!r} enciende el detector. El guión suelto no es sintaxis."
        )


# ── 3. El alfabeto que VIAJA a la tabla ───────────────────────────────────


@pytest.mark.parametrize("mencion", MENCIONES_QUE_SE_PERDIAN)
def test_el_predicado_de_la_consulta_ve_los_escapes_de_markdown(
    mencion: str,
) -> None:
    """El defecto, escrito como test, contra el SQL que viaja de verdad.

    `desc-gpt-6-luna-v1` está en la tabla hoy y tiene 12 menciones así; el
    predicado viejo reportaba 0. Se lee del SQL generado y no de la
    constante: lo que protege al panel es el texto que llega a BigQuery.
    """
    assert re.search(_predicado_de_la_consulta(), mencion), (
        f"El predicado que la consulta manda a BigQuery no ve {mencion!r}. "
        "El guardia va a reportar cero sobre menciones que el renderer parte "
        "en tres `<mark>`."
    )
    assert not re.search(CLASE_VIEJA, mencion), (
        "La clase vieja tampoco lo veía: si ahora lo ve, este test ya no "
        "está midiendo el hueco que vino a cerrar."
    )


def test_el_alfabeto_nuevo_contiene_al_viejo() -> None:
    """Ensanchar, nunca angostar: lo que el detector ya veía lo sigue viendo."""
    faltan = [c for c in _caracteres(CLASE_VIEJA) if c not in ALFABETO]
    assert not faltan, (
        f"El alfabeto nuevo perdió {faltan}. El detector dejaría de ver algo "
        "que antes veía, y nadie se enteraría: el síntoma es un cero."
    )


def test_la_consulta_usa_el_mismo_alfabeto_que_los_tests() -> None:
    """Un solo texto, no dos que se parecen.

    Si el predicado se escribiera dos veces —uno en el SQL y otro acá—,
    arreglar uno dejaría el otro intacto y la suite seguiría verde sobre una
    consulta rota.
    """
    assert _predicado_de_la_consulta() == SINTAXIS_DE_MARKDOWN


def test_los_controles_viajan_dentro_de_la_consulta() -> None:
    """Los controles tienen que estar EN el SQL, no solo en una constante.

    Pasan por el mismo predicado que las menciones reales; un control que se
    quedó en Python no prueba nada sobre lo que corre contra la tabla.
    """
    sql = _sql_de_la_invariante()
    for _clase, mencion, _pos, _fuente in CONTROLES_DE_INVARIANTE:
        assert mencion.replace("\\", "\\\\") in sql, (
            f"El control {mencion!r} no viaja en la consulta."
        )
