"""Persistencia del ranking de Visibilidad — contrato C11.

⚠️ La tabla se llama `visibilidad_marca` y **no** `scores` ni `ranking` a
secas: cubre 1 de las 7 dimensiones del índice. Ver `ranking.py` y
`dimensiones.py`.

**`formula_version` entra a la identidad de la fila (D51).** Hasta D47–D51 la
clave cubría de dónde salían los datos (`run_id`, `matcher_version`) y con qué
pesos (`escenario_pesos`), pero no con qué cuentas. Al cambiar la fórmula, esa
clave habría pisado las 1.708 filas de `alias-v2` con números que miden otra
cosa. El rótulo se deriva de la `Formula` que corrió —ver
`segunlaia/scoring/formula.py`— y por eso ninguna función de este módulo
acepta el rótulo como string.
"""
from __future__ import annotations

import uuid

from segunlaia.scoring import dimensiones as DIM
from segunlaia.scoring.formula import Formula
from segunlaia.scoring.ranking import DIMENSION, DIMENSIONES_DEL_INDICE, FichaMarca

TABLA = "visibilidad_marca"

#: Fecha absoluta en que se elimina el alias deprecado `presencia` (D51).
#: Absoluta y no "en la próxima versión", por lo mismo que D38: el panel
#: proyecta la columna en pantalla y necesita una fecha para agendar.
BAJA_PRESENCIA = "2026-11-01"

MARCA_SCHEMA: list[dict] = [
    {"name": "visibilidad_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "run_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "matcher_version", "type": "STRING", "mode": "REQUIRED"},
    {"name": "escenario_pesos", "type": "STRING", "mode": "REQUIRED"},
    {"name": "calculado_at", "type": "TIMESTAMP", "mode": "REQUIRED"},
    # --- qué es esta fila, sin abrir la documentación ---
    {"name": "dimension", "type": "STRING", "mode": "REQUIRED"},
    {"name": "dimensiones_del_indice", "type": "INT64", "mode": "REQUIRED"},
    # --- identidad ---
    {"name": "brand_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "nombre", "type": "STRING", "mode": "REQUIRED"},
    {"name": "category_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "categoria_marcas", "type": "INT64", "mode": "REQUIRED"},
    # --- el puntaje ---
    {"name": "visibilidad", "type": "FLOAT64", "mode": "REQUIRED"},
    # Alias deprecado de presencia_efectiva, con fecha de baja absoluta
    # (`BAJA_PRESENCIA`). La columna nueva va al FINAL del schema, no acá.
    {"name": "presencia", "type": "FLOAT64", "mode": "REQUIRED"},
    {"name": "prominencia", "type": "FLOAT64", "mode": "NULLABLE"},
    # --- posición, con el empate YA resuelto ---
    {"name": "posicion_categoria", "type": "INT64", "mode": "REQUIRED"},
    {"name": "empatada_con", "type": "STRING", "mode": "REPEATED"},
    {"name": "umbral_empate_categoria", "type": "FLOAT64", "mode": "REQUIRED"},
    {"name": "percentil_en_categoria", "type": "FLOAT64", "mode": "REQUIRED"},
    {"name": "percentil_global", "type": "FLOAT64", "mode": "REQUIRED"},
    # --- cobertura: sobre cuántas respuestas se calculó ---
    {"name": "respuestas", "type": "INT64", "mode": "REQUIRED"},
    # --- cuánto depende del ponderador ---
    {"name": "sensibilidad_pesos", "type": "FLOAT64", "mode": "REQUIRED"},
    {"name": "sensibilidad_alta", "type": "BOOL", "mode": "REQUIRED"},
    # --- apertura por superficie ---
    {"name": "superficies", "type": "RECORD", "mode": "REPEATED", "fields": [
        {"name": "plataforma", "type": "STRING", "mode": "REQUIRED"},
        {"name": "peso", "type": "FLOAT64", "mode": "REQUIRED"},
        {"name": "peso_es_juicio", "type": "BOOL", "mode": "REQUIRED"},
        {"name": "visibilidad", "type": "FLOAT64", "mode": "REQUIRED"},
        {"name": "presencia", "type": "FLOAT64", "mode": "REQUIRED"},
        {"name": "prominencia", "type": "FLOAT64", "mode": "NULLABLE"},
        {"name": "respuestas", "type": "INT64", "mode": "REQUIRED"},
        # Campo nuevo de D51, AL FINAL del STRUCT. No es estética: BigQuery
        # agrega los campos nuevos al final, y el MERGE asigna el ARRAY<STRUCT>
        # entero — si el orden declarado acá no calza con el de la tabla viva,
        # el MERGE falla con un error que habla de tipos y no de orden. Vale
        # para todo campo nuevo del STRUCT, como el de D38.
        {"name": "presencia_efectiva", "type": "FLOAT64", "mode": "NULLABLE"},
    ]},
    # --- D51, al final por la misma razón que arriba ---
    # NULLABLE y no REQUIRED a propósito: BigQuery no deja agregar una
    # columna REQUIRED a una tabla que ya tiene filas, y las 3.416 que ya
    # están NO SE TOCAN. NULL significa 'vis-f1', la fórmula anterior.
    {"name": "formula_version", "type": "STRING", "mode": "NULLABLE"},
    {"name": "presencia_efectiva", "type": "FLOAT64", "mode": "NULLABLE"},
]

DESCRIPCIONES: dict[str, str] = {
    "visibilidad_id":
        "Identidad: sha256(run_id|matcher_version|escenario_pesos|"
        "formula_version|brand_id). LAS CINCO PARTES SON NECESARIAS: las "
        "cuatro primeras dicen de dónde salen los datos y con qué pesos, y "
        "formula_version dice CON QUÉ CUENTAS. Sin ella, cambiar la tabla de "
        "tramos reescribía las filas vigentes con un número que mide otra "
        "cosa, y la tabla quedaba impecable.",
    "run_id":
        "Corrida sobre la que se calculó. Visibilidad solo está definida para "
        "corridas con la batería Alpha: sobre una corrida de la POC saldría "
        "un número que no significa nada comparable, porque el universo es "
        "otro (20 marcas en 3 categorías contra 427 en 55). Los scripts lo "
        "impiden con una compuerta, no con un comentario.",
    "matcher_version":
        "PREDICADO OBLIGATORIO en cualquier agregación, junto con "
        "escenario_pesos. Versión de segunlaia.menciones con la que se "
        "calculó. DOS VERSIONES CONVIVEN EN ESTA TABLA: 'alias-v2' (1.708 "
        "filas, 2026-09-25) es la que el panel sirve hoy y la que hay que "
        "usar salvo indicación contraria; 'alias-v4' (1.708 filas, "
        "2026-10-01) es el recálculo con markdown desescapado (v3) y R1 "
        "refinada (v4), para comparar. Una consulta sin este predicado "
        "mezcla las dos y duplica cada marca.",
    "formula_version":
        "PREDICADO OBLIGATORIO en cualquier agregación, junto con "
        "matcher_version y escenario_pesos. Formato COMPUESTO "
        "'<nombre>+f-<huella>', por ejemplo 'vis-f2+f-ac306ef73522': la "
        "primera mitad dice qué fórmula se quiso correr y la segunda es el "
        "sha256 de TODO lo que mueve el número —reactivos del corpus, tabla "
        "de tramos con sus puntos Y su presencia, corte de offset, regla de "
        "empate por lista, pesos declarados y decimales de redondeo—. La "
        "huella NO se escribe a mano: se deriva del mismo objeto que calcula "
        "(segunlaia/scoring/formula.py), así que una fila rotulada con una "
        "fórmula distinta de la que corrió no se puede construir. "
        "NULL = 'vis-f1', la fórmula anterior a D47-D51 (corpus 1.1+1.3, "
        "tramos 100/70/40/20 por rango puro, sin regla de lista, pesos D "
        "viejos). Las filas NULL son las 3.416 que ya estaban "
        "(conteo de la tabla al 2026-10-06) y NO se "
        "reetiquetaron, por la misma razón que C10 no reetiquetó: el rótulo "
        "está adentro del id.",
    "escenario_pesos":
        "PREDICADO OBLIGATORIO en cualquier agregación. LOS CUATRO ESCENARIOS "
        "ESTÁN MATERIALIZADOS POR CADA matcher_version (427 marcas × 4 = "
        "1.708 filas por versión; con las dos versiones vivas, 3.416 en la "
        "tabla — conteo al 2026-10-06, 'alias-v2' y 'alias-v4'). El vigente "
        "es 'D'. Cuidado: COUNT(DISTINCT brand_id) sobre "
        "la tabla entera sigue dando 427 aunque falte un escenario completo "
        "— la validación miente si no se filtra. Por eso las invariantes se "
        "verifican por escenario Y por matcher_version, nunca sobre el "
        "total.",
    "calculado_at":
        "Cuándo se calculó esta fila. Se REESCRIBE cuando se recalcula: a "
        "diferencia de segunlaia.menciones, que es insert-if-absent porque "
        "una mención observada no cambia, esta tabla es un cálculo derivado "
        "que se rehace cuando llegan respuestas nuevas.",
    "dimension":
        "Siempre 'visibilidad'. ESTA TABLA NO ES EL ÍNDICE SEGUNLAIA: cubre "
        "1 de sus 7 dimensiones, y las otras seis todavía no se calculan. El "
        "mapa completo: " + DIM.descripcion_del_indice() + ". Las dos de "
        "zona privada son las únicas que pueden mostrar algo adverso o "
        "equivocado sobre la marca, y por eso no se publican sin que la "
        "marca lo vea primero.",
    "dimensiones_del_indice":
        f"Siempre {DIM.DIMENSIONES_DEL_INDICE}. Cuántas dimensiones tiene el "
        f"índice completo, de las cuales esta tabla cubre UNA. Pasó de 5 a 7 "
        f"con el mapa cerrado por el equipo: el bloque 1 de la batería se parte en "
        f"tres dimensiones (Visibilidad 1.1, Confiabilidad 1.3, "
        f"Recomendación espontánea 1.2/1.4) porque medían cosas distintas. "
        f"Ninguna dimensión mezcla niveles y los 13 reactivos entran.",
    "brand_id":
        "Marca del universo Alpha. Las 427 aparecen exactamente una vez por "
        "(run_id, matcher_version, escenario_pesos).",
    "nombre":
        "Nombre canónico de la marca, para mostrar. Sale del YAML del "
        "universo, no del texto de las respuestas.",
    "category_id":
        "Categoría en la que compite. Visibilidad se rankea DENTRO de la "
        "categoría: el universo de comparación son las marcas de esta "
        "categoría, no las 427.",
    "categoria_marcas":
        "Cuántas marcas compiten en esta categoría (3 a 18). Hay que "
        "mostrarlo junto a la posición: '1º de 11' dice algo que '1º' no "
        "dice.",
    "visibilidad":
        "Puntaje 0–100 de la dimensión Visibilidad. UN CERO ES UN CERO "
        "MEDIDO, NO UN DATO FALTANTE: significa que ninguna respuesta de su "
        "categoría la nombró — cuántas son lo dice `respuestas` en la misma "
        "fila (36 con la fórmula vieja, 18 con la vigente). Un cero y un "
        "hueco se dibujan distinto. NO es comparable entre categorías: el "
        "puntaje crudo está confundido con el tamaño de la categoría — media "
        "56,0 en las de 3–5 marcas contra 23,7 en las de 13–18 (MEDIDO "
        "2026-10-06 sobre escenario_pesos='D', matcher_version='alias-v2'; "
        "el 57,4 que decía antes no corresponde a ninguna tajada viva de la "
        "tabla). Para comparar entre categorías está percentil_en_categoria.",
    "presencia_efectiva":
        "0–100. Porcentaje de respuestas donde la marca aparece Y ESA "
        "APARICIÓN CUENTA, promediado por superficie y ponderado por "
        "escenario_pesos. NO es 'porcentaje donde aparece': con la tabla de "
        "D49, una mención más allá de los mil caracteres suma 20 puntos de "
        "visibilidad y CERO de presencia. Por eso el nombre cambió — la "
        "columna vieja afirmaba algo falso. NULL en las filas de la fórmula "
        "anterior (formula_version NULL), donde el concepto no existía.",
    "presencia":
        "DEPRECADO — alias de presencia_efectiva, mismo valor. EL NOMBRE ES "
        "FALSO desde D49: una marca puede aparecer y valer 0 acá. SE ELIMINA "
        f"EL {BAJA_PRESENCIA}. Migrar a presencia_efectiva.",
    "prominencia":
        "Qué tan arriba sale cuando sale. DERIVADA: "
        "visibilidad / presencia_efectiva × 100, así que "
        "presencia_efectiva × prominencia / 100 = visibilidad exacto (D27). "
        "OJO: **ya no está acotada a 100**. Una marca que aparece dentro de "
        "los mil caracteres en pocas respuestas y más allá en muchas tiene "
        "visibilidad > presencia_efectiva, porque el tramo lejano puntúa 20 "
        "y presencia 0. Es una consecuencia aritmética de D49 + D27, no un "
        "error de cálculo. NULL cuando presencia_efectiva = 0.",
    "posicion_categoria":
        "Posición 1-based dentro de la categoría, estilo deportivo (1,1,3…). "
        "El empate YA ESTÁ RESUELTO acá. NO SIRVE PARA COMPARAR DOS "
        "MEDICIONES: 105 de 427 marcas cambian de "
        "puesto moviéndose MENOS que el umbral de su categoría, y 47 de ellas "
        "con menos de 1 punto (MEDIDO 2026-10-06 entre los escenarios C y D "
        "con matcher_version='alias-v2') — cruzan la frontera de un grupo de "
        "empate, no "
        "se mueven. Para seguir un cambio hay que comparar visibilidad contra "
        "umbral_empate_categoria.",
    "empatada_con":
        "brand_ids que comparten posicion_categoria con esta marca. "
        "Simétrico. Viaja resuelto para que nadie tenga que reaplicar el "
        "umbral aguas abajo.",
    "umbral_empate_categoria":
        "Piso de ruido de ESTA categoría al 90 % de confianza. Dos marcas "
        "separadas por menos que esto son indistinguibles: es la vara para "
        "comparar dos mediciones. DEPENDE DE matcher_version, porque se mide "
        "sobre las mismas menciones que el puntaje — 3,56 a 9,54 en "
        "'alias-v2' (σ global 3,52) y 3,62 a 9,52 en 'alias-v4' (σ global "
        "3,54), rangos MEDIDOS 2026-10-06 sobre escenario_pesos='D'. "
        "Comparar filas de versiones distintas exige elegir una vara, "
        "no promediarlas.",
    "percentil_en_categoria":
        "Percentil de Hazen (n−rango+0,5)/n dentro de LA CATEGORÍA: n es el "
        "tamaño de la categoría (3 a 18), no 427. Usa el RANGO MEDIO del "
        "grupo de empate, no su mejor posición, así que promedia 50,00 exacto "
        "por identidad algebraica. Ordenar las 427 marcas por este campo es "
        "un uso previsto —es la única forma de comparar entre categorías—, "
        "PERO EL ORDEN RESULTANTE NO ES ORDEN DE VISIBILIDAD: Explora es 1ª "
        "de 6 con visibilidad 35,0 y Mutual de Seguridad es 2ª de 3 con "
        "visibilidad 79,8 y presencia 100,0 (MEDIDO 2026-10-06 sobre "
        "escenario_pesos='D', matcher_version='alias-v2'). Son dos preguntas "
        "distintas: "
        "«cuánto de tu categoría le ganaste» y «cuánto te nombran».",
    "percentil_global":
        "DEPRECADO — alias de percentil_en_categoria, mismo valor. EL NOMBRE "
        "ES FALSO: el percentil es dentro de la categoría, no del universo de "
        "427 marcas. SE ELIMINA EL 2026-10-16. Migrar a "
        "percentil_en_categoria.",
    "respuestas":
        "Cobertura: sobre cuántas respuestas se calculó. Con la fórmula "
        "vigente son 18 = 6 superficies × 1 reactivo (1.1) × 3 "
        "repeticiones; en las filas de formula_version NULL son 36, porque "
        "el corpus incluía 1.3. D47 sacó 1.3 de Visibilidad: pasa a ser la "
        "dimensión Confiabilidad, que todavía no se calcula. Todas las "
        "marcas de una categoría comparten el mismo corpus, porque los "
        "reactivos de categoría no nombran a la marca.",
    "sensibilidad_pesos":
        "Rango del puntaje entre los cuatro escenarios de pesos. Señal "
        "continua de cuánto depende el número del ponderador; las marcas "
        "concentradas en pocas superficies son las que más se mueven.",
    "sensibilidad_alta":
        "sensibilidad_pesos > 2 × umbral_empate_categoria. Son 36 de 427 "
        "marcas, el 8,4 % de las 1.708 filas de una matcher_version (MEDIDO "
        "2026-10-06 sobre 'alias-v2'). ES PROPIEDAD DE LA MARCA Y NO DE LA "
        "FILA: la sensibilidad se mide ENTRE escenarios, así que las 36 son "
        "las mismas en los cuatro. El factor 2 sale de la distribución: a 1× "
        "se encendería en el 37,2 % de las filas (misma medición) y dejaría "
        "de ser una advertencia.",
    "superficies":
        "Apertura por superficie: el puntaje que cada una da por su cuenta. "
        "Es lo que hace accionable la ficha — 80 % en una superficie y 10 % "
        "en otra es un problema distinto a 45 % en todas.",
    "superficies.plataforma":
        "Una de las seis superficies medidas: chatgpt, claude, copilot, "
        "gemini, google_ai_mode, perplexity. Las seis aparecen en todas las "
        "filas.",
    "superficies.peso":
        "Peso normalizado de esta superficie en el escenario de esta fila "
        "(suman 1). En el escenario vigente D los declarados suman 100,00 "
        "EXACTO desde D48, así que el 30,9 % de ChatGPT es 30,9 % y no "
        "30,96 %: la advertencia vieja sobre el redondeo ya no aplica a D.",
    "superficies.peso_es_juicio":
        "TRUE significa que ese peso NO SALE DE UNA MEDICIÓN. **Desde D48 es "
        "FALSE en las seis superficies.** Hasta D48 era TRUE en "
        "google_ai_mode, porque el estudio no podía capturar una superficie "
        "pasiva que nadie elige y su 30,8 % codificaba una decisión nuestra. "
        "La encuesta de uso de plataformas (ver `scoring/pesos.py`; base «uso "
        "frecuente») la midió en 27,0 % y el peso dejó de ser "
        "juicio. Las "
        "filas de formula_version NULL siguen trayendo TRUE, que era cierto "
        "cuando se escribieron.",
    "superficies.visibilidad":
        "Puntaje 0–100 que da esta superficie por su cuenta, sin ponderar. Es "
        "la media interna de la superficie, calculada con la misma mecánica "
        "de tramos que el puntaje general.",
    "superficies.presencia_efectiva":
        "Presencia efectiva sobre las 3 respuestas de esta superficie. Solo "
        "toma 4 VALORES POSIBLES (0, 33,3, 66,7, 100), contra los 7 de "
        "antes: el corpus pasó de 2 reactivos a 1 (D47) y el paso de 16,7 a "
        "33,3 puntos. CONSECUENCIA PARA QUIEN DIBUJE: dos marcas separadas "
        "por una sola respuesta quedan al DOBLE de distancia que antes, así "
        "que una diferencia de presencia por superficie es menos informativa "
        "de lo que su tamaño sugiere.",
    "superficies.presencia":
        f"DEPRECADO — alias de superficies.presencia_efectiva. SE ELIMINA EL "
        f"{BAJA_PRESENCIA}.",
    "superficies.prominencia":
        "Qué tan arriba sale en esta superficie cuando sale. NULL si la marca "
        "no aparece en ninguna de sus respuestas — cuántas son lo dice "
        "`superficies.respuestas` en la misma fila: 6 con la fórmula vieja, "
        "3 con la vigente.",
    "superficies.respuestas":
        "Cobertura de esta superficie: 3 = 1 reactivo × 3 repeticiones con "
        "la fórmula vigente (6 en las filas de formula_version NULL).",
}


def schema_api() -> list[dict]:
    """El schema con las descripciones incorporadas.

    Las descripciones viven acá y no solo en la documentación porque **la gente
    lee el schema**. Una advertencia que existe únicamente en la prosa no
    existe para quien hace un `DESCRIBE` o abre la consola. Es el caso C9
    aplicado a nosotros: quien leía el schema quedaba bien informado y quien
    leía la prosa, mal.
    """
    def con(campos, prefijo=""):
        out = []
        for f in campos:
            g = {**f, "description": DESCRIPCIONES[f"{prefijo}{f['name']}"]}
            if f["type"] == "RECORD":
                g["fields"] = con(f["fields"], f"{prefijo}{f['name']}.")
            out.append(g)
        return out
    return con(MARCA_SCHEMA)


#: Cómo se rotulan las columnas que la fórmula anterior ya tenía y que D47-D51
#: cambiaron de sentido. Va al principio para que se lea antes que lo demás.
_CONGELADA = ("CONGELADA (fórmula vis-f1, anterior a D47-D51; último cálculo "
              "2026-10-01). ")

#: **Descripciones de la tabla VIVA, que está congelada**.
#: `DESCRIPCIONES` describe el esquema rediseñado por D47-D51 —con
#: `formula_version` y `presencia_efectiva`—, que la tabla viva nunca recibió:
#: sus 3.416 filas son de `vis-f1` (calculado_at 2026-09-25 a 2026-10-01) y no
#: tiene esas columnas. Escribirle `DESCRIPCIONES` tal cual sería afirmar que
#: `presencia` es un alias, que `respuestas` vale 18 o que el id lleva la
#: fórmula: nada de eso es cierto de esta tabla.
#:
#: Solo están las columnas cuyo texto del rediseño es FALSO para la tabla
#: congelada; el resto (posición, umbral, percentil, sensibilidad y
#: escenarios) usa `DESCRIPCIONES`, cuyas cifras están medidas y fechadas
#: sobre estas mismas filas. Los hechos de abajo se leyeron de la tabla el
#: 2026-10-14: 3.416 `visibilidad_id` distintos, `respuestas` = 36 y
#: `dimensiones_del_indice` = 5 en todas, `peso_es_juicio` TRUE solo en
#: google_ai_mode, `prominencia` máxima 100.
DESCRIPCIONES_CONGELADA: dict[str, str] = {
    "visibilidad_id":
        _CONGELADA + "Identidad: sha256(run_id|matcher_version|"
        "escenario_pesos|brand_id). NO lleva formula_version: esta tabla no "
        "tiene esa columna, porque la fórmula nunca cambió mientras se "
        "escribió. La medición vigente está en dimension_marca.",
    "dimension":
        "Siempre 'visibilidad'. ESTA TABLA NO ES EL ÍNDICE SEGUNLAIA: cubre "
        "una de sus dimensiones, con la fórmula anterior a D47 (corpus 1.1 + "
        "1.3 juntos). El índice vigente se calcula en dimension_marca.",
    "dimensiones_del_indice":
        "Siempre 5: es el rótulo del mapa de 5 dimensiones que regía cuando "
        "se calculó, y no se reescribió. El mapa vigente tiene 7 (C9).",
    "visibilidad":
        _CONGELADA + "Puntaje 0–100. UN CERO ES UN CERO MEDIDO, NO UN DATO "
        "FALTANTE: ninguna de las 36 respuestas de su categoría la nombró. "
        "NO es comparable entre categorías: está confundido con el tamaño de "
        "la categoría (media 56,0 en las de 3–5 marcas contra 23,7 en las de "
        "13–18; MEDIDO 2026-10-06 sobre escenario_pesos='D', "
        "matcher_version='alias-v2'). Para comparar está "
        "percentil_en_categoria. No es el puntaje de dimension_marca.",
    "presencia":
        _CONGELADA + "0–100. Porcentaje de respuestas donde la marca "
        "aparece, promediado por superficie y ponderado por escenario_pesos. "
        "NO es la presencia_efectiva de dimension_marca: allá una mención "
        "más allá de los mil caracteres cuenta cero, y acá cuenta.",
    "prominencia":
        _CONGELADA + "0–100. Qué tan arriba sale cuando sale. DERIVADA: "
        "visibilidad / presencia × 100, así que presencia × prominencia / "
        "100 = visibilidad. Acotada a 100 en esta tabla (máximo medido "
        "2026-10-14: 100). NULL cuando presencia = 0.",
    "respuestas":
        _CONGELADA + "Cobertura: siempre 36 = 6 superficies × 2 reactivos "
        "(1.1 y 1.3) × 3 repeticiones. D47 sacó 1.3 de Visibilidad, así que "
        "la fórmula vigente usa 18.",
    "superficies.peso":
        "Peso normalizado de esta superficie en el escenario de esta fila "
        "(suman 1). Los pesos declarados con que se calculó venían "
        "redondeados y sumaban 99,8, por eso el 30,8 % de ChatGPT es 30,86 % "
        "real. Desde D48 los declarados suman 100,00 exacto; esta tabla no "
        "lo recibió.",
    "superficies.peso_es_juicio":
        "TRUE significa que ese peso NO SALE DE UNA MEDICIÓN. En esta tabla "
        "es TRUE solo en google_ai_mode (verificado 2026-10-14 en las 3.416 "
        "filas): una superficie pasiva que el estudio de uso no podía "
        "capturar, así que su 30,8 % codificaba una decisión. Desde D48 la "
        "encuesta de uso de plataformas (ver `scoring/pesos.py`) la midió y "
        "es FALSE en las seis, pero solo en dimension_marca.",
    "superficies.presencia":
        "Porcentaje de las 6 respuestas de esta superficie donde la marca "
        "aparece. Solo toma 7 valores posibles (0, 16,7, 33,3, …, 100). No "
        "es presencia_efectiva: esta tabla no tiene esa columna.",
    "superficies.prominencia":
        "Qué tan arriba sale en esta superficie cuando sale. NULL si la "
        "marca no aparece en ninguna de sus 6 respuestas.",
    "superficies.respuestas":
        "Cobertura de esta superficie: siempre 6 = 2 reactivos × 3 "
        "repeticiones (la fórmula vigente usa 3).",
}


def schema_congelada() -> list[dict]:
    """El schema de la tabla VIVA, con las descripciones que le corresponden.

    Es `MARCA_SCHEMA` sin los campos que D51 agregó (`CAMPOS_NUEVOS`: la tabla
    viva no los tiene) y con `DESCRIPCIONES_CONGELADA` por encima de
    `DESCRIPCIONES`. Lo usa `sincronizar_descripciones`; `schema_api()` sigue
    siendo el esquema rediseñado, para quien escriba una tabla nueva.
    """
    def con(campos, prefijo=""):
        out = []
        for f in campos:
            clave = f"{prefijo}{f['name']}"
            if clave in CAMPOS_NUEVOS:
                continue
            desc = DESCRIPCIONES_CONGELADA.get(clave, DESCRIPCIONES[clave])
            g = {**f, "description": desc}
            if f["type"] == "RECORD":
                g["fields"] = con(f["fields"], f"{clave}.")
            out.append(g)
        return out
    return con(MARCA_SCHEMA)


CLUSTERING = ["run_id", "category_id"]


def visibilidad_id(run_id: str, matcher_version: str, escenario: str,
                   formula: Formula, brand_id: str) -> str:
    """Identidad de una fila de C11.

    Lleva `matcher_version` **y** `escenario_pesos` a propósito, por la misma
    razón que C10 lleva `matcher_version`: varias configuraciones conviven en
    la tabla y se comparan por consulta. Y por la misma razón, **los tres son
    predicado obligatorio en cualquier agregación**.

    **`formula` es un objeto `Formula`, no un string, y eso es el punto.** El
    rótulo sale de `formula.version`, que es el sha256 de todo lo que mueve el
    número. Para escribir una fila rotulada con una fórmula distinta de la que
    corrió habría que construir otra `Formula` — y entonces el número tampoco
    sería el mismo. No es una convención que haya que recordar: no hay firma
    que acepte el rótulo suelto.

    Consecuencia directa: las 1.708 filas vigentes de `alias-v2` tienen ids
    que la fórmula nueva **no puede generar**, así que el MERGE —que empareja
    por `visibilidad_id`— nunca las encuentra. Son intocables por aritmética,
    no por disciplina.
    """
    import hashlib
    if not isinstance(formula, Formula):
        raise TypeError(
            f"visibilidad_id espera una Formula y llegó {type(formula).__name__}: "
            f"el rótulo se deriva de la fórmula que corrió, no se pasa suelto")
    cadena = "|".join([run_id, matcher_version, escenario, formula.version,
                       brand_id])
    return hashlib.sha256(cadena.encode("utf-8")).hexdigest()


def create_table_sql(project: str, dataset: str, tabla: str = TABLA) -> str:
    def tipo(f):
        if f["type"] == "RECORD":
            dentro = ", ".join(
                f"{g['name']} {g['type']}"
                + ("" if g["mode"] == "NULLABLE" else " NOT NULL")
                for g in f["fields"])
            return f"ARRAY<STRUCT<{dentro}>>"
        if f["mode"] == "REPEATED":
            return f"ARRAY<{f['type']}>"
        return f["type"] + ("" if f["mode"] == "NULLABLE" else " NOT NULL")
    cols = ",\n".join(f"  {f['name']} {tipo(f)}" for f in MARCA_SCHEMA)
    return (f"CREATE TABLE IF NOT EXISTS `{project}.{dataset}.{tabla}` (\n"
            f"{cols}\n)\nCLUSTER BY {', '.join(CLUSTERING)}")


#: Campos que D51 agrega a una tabla que YA EXISTE, en el orden en que
#: BigQuery los va a dejar (al final de su nivel).
CAMPOS_NUEVOS: tuple[str, ...] = (
    "formula_version", "presencia_efectiva", "superficies.presencia_efectiva")


def migrar_schema(client, project: str, dataset: str, tabla: str = TABLA,
                  *, dry_run: bool = True, schema=None) -> list[str]:
    """Lleva la tabla viva al schema de D51 **sin tocar ninguna fila**.

    Por la API y no por DDL: `ALTER TABLE ADD COLUMN` no agrega campos dentro
    de un `STRUCT` anidado, y `superficies` necesita uno. `update_table` sí, y
    además deja ver el schema resultante antes de mandarlo.

    **La guarda es lo que importa.** Antes de mandar nada verifica que cada
    campo que ya existe siga igual —nombre, tipo, modo y POSICIÓN— y se niega
    si alguno cambiaría. Un schema que reordena o re-tipa columnas es la forma
    silenciosa de perder datos de una tabla que nadie quiere tocar: acá falla
    ruidoso y no manda la petición.

    Agregar columnas no reescribe filas, así que las 1.708 de `alias-v2`
    quedan como están, con los campos nuevos en NULL — que es el valor con
    significado declarado, no un hueco.

    Devuelve la lista de campos agregados. Con `dry_run` no manda nada.

    La **deriva** que encuentre —columnas que la tabla viva tiene más
    permisivas que el contrato— se imprime y no bloquea: BigQuery no deja
    apretar un NULLABLE a REQUIRED, así que tratarla como error haría
    imposible toda migración futura por una diferencia que ya existe.
    """
    from google.cloud import bigquery
    ref = f"{project}.{dataset}.{tabla}"
    viva = client.get_table(ref)
    # `schema` permite reusar ESTA guarda para otra tabla del índice en vez
    # de escribir una segunda migración: lo que vale acá es la verificación,
    # no el schema concreto. `dimension_marca` la usa con su COMPARABLE.
    deseado = [bigquery.SchemaField.from_api_repr(f)
               for f in (schema if schema is not None else schema_api())]
    actual = list(viva.schema)

    # BigQuery devuelve los nombres LEGACY del tipo ('INTEGER', 'FLOAT',
    # 'BOOLEAN') y el schema declarado usa los estándar ('INT64', 'FLOAT64',
    # 'BOOL'). Son el mismo tipo: comparar los strings crudos hace fallar la
    # guarda por una diferencia de vocabulario y no de schema.
    EQUIV = {"INTEGER": "INT64", "FLOAT": "FLOAT64", "BOOLEAN": "BOOL"}

    def tipo(f):
        return EQUIV.get(f.field_type, f.field_type)

    def chequear(viejos, nuevos, prefijo=""):
        """`prefijo` vacío = nivel raíz, donde el ORDEN no se exige.

        La distinción no es laxitud: el MERGE de esta tabla lista las
        columnas de raíz por NOMBRE —`merge_sql` dejó de usar `INSERT ROW`
        justamente por eso— así que ahí el orden es indiferente, y de hecho
        ya difiere: `percentil_en_categoria` entró con un `ALTER TABLE` y
        quedó al final de la tabla viva. Dentro de un `STRUCT` sí se exige,
        porque el MERGE asigna `superficies` entero y ahí el orden es parte
        del tipo.
        """
        raiz = prefijo == ""
        agregados = []
        nuevos_por_nombre = {f.name: (i, f) for i, f in enumerate(nuevos)}
        for i, f in enumerate(viejos):
            if f.name not in nuevos_por_nombre:
                raise ValueError(
                    f"{prefijo}{f.name} existe en la tabla y no en el schema "
                    f"nuevo: esto BORRARÍA una columna, no se manda nada")
            j, g = nuevos_por_nombre[f.name]
            if tipo(f) != tipo(g):
                raise ValueError(
                    f"{prefijo}{f.name} cambia de tipo: {tipo(f)} → "
                    f"{tipo(g)}. No se manda nada.")
            if f.mode != g.mode:
                if (f.mode, g.mode) != ("NULLABLE", "REQUIRED"):
                    raise ValueError(
                        f"{prefijo}{f.name} cambia de modo {f.mode} → "
                        f"{g.mode}. No se manda nada.")
                # La tabla viva es MÁS permisiva que el schema declarado, y
                # BigQuery no deja apretar un NULLABLE a REQUIRED. No es un
                # bloqueo de la migración, es DERIVA ya existente: pasa
                # cuando una columna entró con ALTER TABLE ADD COLUMN, que la
                # crea NULLABLE aunque el contrato la declare REQUIRED. Se
                # reporta en vez de taparse.
                deriva.append(
                    f"{prefijo}{f.name}: viva NULLABLE, declarada REQUIRED")
            if not raiz and i != j:
                raise ValueError(
                    f"{prefijo}{f.name} cambia de posición dentro del STRUCT: "
                    f"{i} → {j}. El MERGE asigna el STRUCT entero y el orden "
                    f"es parte del tipo. No se manda nada.")
            if f.field_type == "RECORD":
                agregados += chequear(list(f.fields), list(g.fields),
                                      f"{prefijo}{f.name}.")
        viejos_nombres = {f.name for f in viejos}
        agregados += [f"{prefijo}{f.name}" for f in nuevos
                      if f.name not in viejos_nombres]
        return agregados

    deriva: list[str] = []
    agregados = chequear(actual, deseado)
    if deriva:
        print("  deriva schema declarado vs tabla viva: " + "; ".join(deriva))
    if agregados and not dry_run:
        viva.schema = deseado
        client.update_table(viva, ["schema"])
    return agregados


_MERGE = """
MERGE `{target}` T
USING `{staging}` S
ON T.visibilidad_id = S.visibilidad_id
WHEN MATCHED THEN UPDATE SET
  calculado_at = S.calculado_at, visibilidad = S.visibilidad,
  presencia_efectiva = S.presencia_efectiva,
  presencia = S.presencia, prominencia = S.prominencia,
  posicion_categoria = S.posicion_categoria, empatada_con = S.empatada_con,
  umbral_empate_categoria = S.umbral_empate_categoria,
  percentil_en_categoria = S.percentil_en_categoria,
  percentil_global = S.percentil_global, respuestas = S.respuestas,
  sensibilidad_pesos = S.sensibilidad_pesos,
  sensibilidad_alta = S.sensibilidad_alta, superficies = S.superficies,
  nombre = S.nombre, category_id = S.category_id,
  categoria_marcas = S.categoria_marcas
WHEN NOT MATCHED THEN INSERT ({columnas}) VALUES ({valores})
"""


def merge_sql(target: str, staging: str) -> str:
    """Upsert, **al revés que C10**.

    La rama de inserción lista las columnas **explícitamente** y no usa
    `INSERT ROW`. `INSERT ROW` mapea por POSICIÓN, así que basta con que el
    orden de la tabla viva difiera del schema declarado para que el MERGE
    entero falle — y difiere en cuanto alguien agrega una columna con
    `ALTER TABLE ADD COLUMN`, que la deja al final. Pasó de verdad al entrar
    D38: el error decía «Value has type FLOAT64 which cannot be inserted into
    column respuestas», que no menciona ni la columna nueva ni el orden.

    C10 es insert-if-absent porque una mención observada no cambia: el texto
    ya se pagó y es inmutable. Una fila de C11 es un **cálculo derivado** que
    se rehace cuando llegan respuestas nuevas —y la corrida sigue creciendo—,
    así que tiene que poder actualizarse en su lugar. La identidad no cambia
    (mismo `run_id`, `matcher_version`, `escenario` y `brand_id`); cambia el
    número.
    """
    columnas = ", ".join(f["name"] for f in MARCA_SCHEMA)
    valores = ", ".join(f"S.{f['name']}" for f in MARCA_SCHEMA)
    return _MERGE.format(target=target, staging=staging,
                         columnas=columnas, valores=valores)


def fila(f: FichaMarca, *, run_id: str, matcher_version: str,
         formula: Formula, nombre: str, calculado_at) -> dict:
    """Una fila de C11. **El escenario sale de la fórmula**, no de un
    parámetro propio: son el mismo dato, y dos parámetros pueden divergir."""
    escenario = formula.escenario
    return {
        "visibilidad_id": visibilidad_id(run_id, matcher_version, escenario,
                                         formula, f.brand_id),
        "run_id": run_id,
        "matcher_version": matcher_version,
        "escenario_pesos": escenario,
        "formula_version": formula.version,
        "calculado_at": calculado_at.isoformat(),
        "dimension": DIMENSION,
        "dimensiones_del_indice": DIMENSIONES_DEL_INDICE,
        "brand_id": f.brand_id,
        "nombre": nombre,
        "category_id": f.category_id,
        "categoria_marcas": f.categoria_marcas,
        "visibilidad": round(f.visibilidad, formula.decimales),
        "presencia_efectiva": round(f.presencia_efectiva, formula.decimales),
        # Alias deprecado (D51). Mismo valor, se elimina el 2026-11-01.
        "presencia": round(f.presencia_efectiva, formula.decimales),
        "prominencia": None if f.prominencia is None
                       else round(f.prominencia, formula.decimales),
        "posicion_categoria": f.posicion_categoria,
        "empatada_con": list(f.empatada_con),
        "umbral_empate_categoria": round(f.umbral_empate_categoria,
                                         formula.decimales),
        "percentil_en_categoria": round(f.percentil_en_categoria,
                                        formula.decimales),
        # Alias deprecado (D38). Mismo valor, se elimina el 2026-10-16.
        "percentil_global": round(f.percentil_en_categoria, formula.decimales),
        "respuestas": f.respuestas,
        "sensibilidad_pesos": round(f.sensibilidad_pesos, formula.decimales),
        "sensibilidad_alta": f.sensibilidad_alta,
        "superficies": [{
            "plataforma": s.plataforma, "peso": round(s.peso, 6),
            "peso_es_juicio": s.peso_es_juicio,
            "visibilidad": round(s.visibilidad, formula.decimales),
            "presencia_efectiva": round(s.presencia_efectiva, formula.decimales),
            "presencia": round(s.presencia_efectiva, formula.decimales),
            "prominencia": None if s.prominencia is None
                           else round(s.prominencia, formula.decimales),
            "respuestas": s.respuestas,
        } for s in f.superficies],
    }


def verificar_rotulo(filas: list[dict], formula: Formula) -> None:
    """Ninguna fila puede ir rotulada con otra fórmula que la que corrió.

    Redundante con `fila()`, que deriva el rótulo del mismo objeto — y a
    propósito. Es una comprobación de dos líneas en el único punto donde el
    error sería irreversible: una vez escritas, las filas mal rotuladas no se
    distinguen de las buenas salvo recalculando todo.

    Verifica también el `visibilidad_id`, que es lo que de verdad protege a
    las filas que ya están: un id reconstruible es un id que nadie falsificó.
    """
    esperado = formula.version
    for f in filas:
        if f.get("formula_version") != esperado:
            raise ValueError(
                f"fila de {f.get('brand_id')!r} rotulada "
                f"{f.get('formula_version')!r} y la fórmula que corrió es "
                f"{esperado!r} — no se escribe nada")
        propio = visibilidad_id(f["run_id"], f["matcher_version"],
                                f["escenario_pesos"], formula, f["brand_id"])
        if f["visibilidad_id"] != propio:
            raise ValueError(
                f"el visibilidad_id de {f.get('brand_id')!r} no se reconstruye "
                f"desde sus propias columnas: la fila no la armó fila()")


def escribir(client, project: str, dataset: str, filas: list[dict],
             formula: Formula, tabla: str = TABLA) -> int:
    from google.cloud import bigquery
    if not filas:
        return 0
    verificar_rotulo(filas, formula)
    target = f"{project}.{dataset}.{tabla}"
    staging = f"{project}.{dataset}._staging_{tabla}_{uuid.uuid4().hex[:12]}"
    # `schema_api()` y no el schema pelado por consistencia, aunque acá da
    # igual: esta tabla es de staging, se borra al final, y el MERGE escribe
    # FILAS y no schema — las descripciones del destino no se tocan. El
    # mutante que cambia esta línea sobrevive por eso, y es equivalente.
    schema = [bigquery.SchemaField.from_api_repr(f) for f in schema_api()]
    cfg = bigquery.LoadJobConfig(
        schema=schema,
        write_disposition=bigquery.WriteDisposition.WRITE_TRUNCATE)
    client.load_table_from_json(filas, staging, job_config=cfg).result()
    try:
        job = client.query(merge_sql(target, staging))
        job.result()
        return job.num_dml_affected_rows or 0
    finally:
        client.delete_table(staging, not_found_ok=True)
