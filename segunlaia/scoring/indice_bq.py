"""Las dos tablas del índice — D54. **PROPUESTA: todavía no se crean.**

D54 parte C11 en dos:

* **`dimension_marca`** — lo que TODA dimensión produce, con el mismo
  esquema en todas (las columnas son comunes; el PUNTAJE no es comparable
  entre dimensiones: 0–100 en Visibilidad, −100 a 100 en las de juicio con
  signo, D57). Una fila por `(brand_id, dimension, escenario_pesos,
  category_id)`, con la huella de fórmula adentro de la identidad.
* **`visibilidad_detalle`** — la anatomía propia de Visibilidad: presencia
  efectiva, prominencia, umbral de empate y la apertura por superficie con
  esas dos métricas. Una fila por fila de la tabla comparable, con la misma
  identidad como FK.

Por qué la categoría es clave y no atributo
-------------------------------------------
La tabla vieja tenía una fila por marca con `category_id` de columna
descriptiva, lo que presupone **una categoría por marca**. D42 derogó esa
premisa: Colun compite en lácteos y en alimentos, y no le va igual en las dos.
Con la categoría en el grano, Colun tiene una fila por categoría, cada una con
su `posicion_categoria`, su percentil y su umbral.

Mientras D53 no esté aplicado cada marca tiene una sola categoría y el conteo
no cambia. **El grano se decide ahora para no migrar después de escribir**,
que es la única razón por la que vale decidirlo antes de necesitarlo.

La trampa de contar
-------------------
Para las dimensiones de marca (D4–D7) el **puntaje se repite** entre las
categorías de una marca y solo cambian las columnas de ranking. No es
redundancia: el puntaje es propiedad de `(marca, dimensión, escenario)` y el
ranking es propiedad del **universo contra el que se compara**.

La consecuencia operativa es que **un `AVG` o un `COUNT` suelto sobre esta
tabla cuenta doble a las marcas multi-categoría**. Es la misma clase de trampa
que `matcher_version` y `escenario_pesos` como predicado obligatorio, y se
documenta igual: **en el schema**, no solo en el `.md`, porque la gente lee el
schema.

La identidad
------------
`dimension_id = sha256(run_id|matcher_version|escenario_pesos|formula_version|
dimension|brand_id|category_id)` — las cuatro claves del grano, más de dónde
salieron los datos, más con qué cuentas.

Misma doctrina que `formula.py`: **no existe ninguna función que acepte la
clave armada como string.** `Clave` es un `frozen dataclass` que recibe la
`Formula` que corrió y deriva el rótulo y el hash; `fila_comparable` y
`fila_detalle` reciben esa `Clave`. Para escribir una fila mal rotulada habría
que construir otra `Clave` con otra `Formula`, y entonces el número tampoco
sería el mismo.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

from segunlaia.scoring import dimensiones as DIM
from segunlaia.scoring.formula import Formula
from segunlaia.scoring.piso_ruido import Z as CONFIANZAS
from segunlaia.scoring.ranking import FACTOR_SENSIBILIDAD, FichaMarca

TABLA_COMPARABLE = "dimension_marca"

#: `confianza_umbral` de las filas con puesto estricto por puntaje:
#: no hay piso de ruido ni nivel de confianza.
SIN_MARGEN = "sin_margen"
TABLA_DETALLE = "detalle_presencia"

#: La vista que el panel consume. **Se define por el ATRIBUTO `zona`, no por
#: enumerar las dimensiones que hoy son públicas.** Un
#: `WHERE dimension IN (…)` repartido entre consumidores reimplementa la
#: política de qué es público en cada consulta, y el día que alguien escriba
#: una nueva y omita el predicado, Riesgo reputacional y Consistencia de la
#: ficha llegan a una pantalla sin que nada se ponga rojo: la consulta anda y
#: devuelve filas que se ven bien.
#:
#: El nombre dice QUÉ contiene y no CUÁNTAS son: «las cinco públicas»
#: envejece en cuanto una dimensión cambie de clase, y el contenido no.
VISTA_PUBLICA = "dimension_marca_publica"


class ErrorIndice(ValueError):
    """Clave o fila imposible."""


@dataclass(frozen=True)
class Clave:
    """La identidad de una fila del índice. **El grano completo.**

    `formula` es un objeto, no un string: de ahí sale `formula_version`, y de
    ahí sale que el rótulo no se pueda falsificar.
    """
    run_id: str
    matcher_version: str
    formula: Formula
    dimension: str
    brand_id: str
    category_id: str
    #: Nivel de confianza con el que se midió el piso de ruido ("68"/"90"/
    #: "95"). **Entra en la identidad y no es decorativo.** Determina
    #: `umbral_empate_categoria`, y por ahí `posicion_categoria`,
    #: `empatada_con` y `percentil_en_categoria`. Sin él, poblar al 90 % y
    #: después al 95 % produce filas con el MISMO `dimension_id` y números de
    #: ranking distintos: el MERGE las pisa y nadie puede decir qué vara se
    #: usó. Es el mismo defecto que `prominencia_derivada`, un nivel más
    #: arriba y en la identidad en vez de en el rótulo.
    confianza: str
    #: El conjunto de supresiones humanas vigente, ya materializado. **Entra
    #: en la identidad SOLO cuando no está vacío**, y la asimetría es
    #: deliberada:
    #:
    #: Una fila calculada sin supresiones y una calculada antes de que las
    #: supresiones existieran son el MISMO número con el MISMO insumo — no hay
    #: nada que distinguir. Meter el rótulo del conjunto vacío en el hash
    #: cambiaría el `dimension_id` de las **3.416 filas ya escritas** en
    #: `dimension_marca` sin que ningún número se hubiera movido, y el MERGE
    #: las duplicaría en vez de encontrarlas.
    #:
    #: En cuanto hay una sola supresión el número SÍ cambia, y la identidad
    #: cambia con él. Esa es la propiedad que importa: **el rótulo se mueve
    #: cuando se mueve la cifra, no cuando se mueve el código.**
    supresiones: object | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.formula, Formula):
            raise ErrorIndice(
                f"Clave espera una Formula y llegó "
                f"{type(self.formula).__name__}: el rótulo se deriva de la "
                f"fórmula que corrió, no se pasa suelto")
        # Que la dimensión exista no es cosmético: `dimension` es parte del
        # hash, así que un typo crearía una familia de filas fantasma que
        # ninguna consulta encontraría y ninguna invariante contaría.
        DIM.por_clave(self.dimension)
        if self.formula.regla_puesto is not None:
            if self.confianza != SIN_MARGEN:
                raise ErrorIndice(
                    f"{self.formula.nombre} no tiene margen de ruido: la "
                    f"confianza es {SIN_MARGEN!r}, llegó {self.confianza!r}")
        elif self.confianza not in CONFIANZAS:
            raise ErrorIndice(
                f"confianza {self.confianza!r} desconocida; las medibles son "
                f"{sorted(CONFIANZAS)}. No hay default: la vara con la que se "
                f"rankea tiene que quedar en el log y en la fila")
        for campo in ("run_id", "matcher_version", "brand_id", "category_id"):
            if not getattr(self, campo):
                raise ErrorIndice(f"{campo} vacío en la clave")
        if "|" in self.brand_id or "|" in self.category_id:
            raise ErrorIndice(
                "ni brand_id ni category_id pueden traer '|': es el separador "
                "del hash y dos claves distintas colisionarían")

    @property
    def escenario_pesos(self) -> str:
        return self.formula.escenario

    @property
    def formula_version(self) -> str:
        return self.formula.version

    @property
    def supresiones_version(self) -> str | None:
        return self.supresiones.version if self.supresiones is not None else None

    @property
    def dimension_id(self) -> str:
        partes = [self.run_id, self.matcher_version,
                  self.escenario_pesos, self.formula_version,
                  self.confianza, self.dimension, self.brand_id,
                  self.category_id]
        if self.supresiones is not None and len(self.supresiones):
            partes.append(self.supresiones.version)
        return hashlib.sha256("|".join(partes).encode("utf-8")).hexdigest()

    def columnas(self) -> dict:
        return {
            "dimension_id": self.dimension_id,
            "run_id": self.run_id,
            "matcher_version": self.matcher_version,
            "escenario_pesos": self.escenario_pesos,
            "formula_version": self.formula_version,
            "confianza_umbral": self.confianza,
            "supresiones_version": self.supresiones_version,
            "dimension": self.dimension,
            "brand_id": self.brand_id,
            "category_id": self.category_id,
        }


_GRANO = ("Parte del GRANO de la tabla: una fila por (brand_id, dimension, "
          "escenario_pesos, category_id) y corrida. ")

COMPARABLE_SCHEMA: list[dict] = [
    {"name": "dimension_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "run_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "matcher_version", "type": "STRING", "mode": "REQUIRED"},
    {"name": "escenario_pesos", "type": "STRING", "mode": "REQUIRED"},
    {"name": "formula_version", "type": "STRING", "mode": "REQUIRED"},
    {"name": "confianza_umbral", "type": "STRING", "mode": "REQUIRED"},
    {"name": "supresiones_version", "type": "STRING", "mode": "NULLABLE"},
    {"name": "calculado_at", "type": "TIMESTAMP", "mode": "REQUIRED"},
    {"name": "dimension", "type": "STRING", "mode": "REQUIRED"},
    {"name": "dimensiones_del_indice", "type": "INT64", "mode": "REQUIRED"},
    {"name": "zona", "type": "STRING", "mode": "REQUIRED"},
    {"name": "brand_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "nombre", "type": "STRING", "mode": "REQUIRED"},
    {"name": "category_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "categoria_marcas", "type": "INT64", "mode": "REQUIRED"},
    {"name": "puntaje", "type": "FLOAT64", "mode": "REQUIRED"},
    {"name": "posicion_categoria", "type": "INT64", "mode": "REQUIRED"},
    {"name": "empatada_con", "type": "STRING", "mode": "REPEATED"},
    {"name": "percentil_en_categoria", "type": "FLOAT64", "mode": "REQUIRED"},
    {"name": "respuestas", "type": "INT64", "mode": "REQUIRED"},
    {"name": "umbral_empate_categoria", "type": "FLOAT64", "mode": "NULLABLE"},
    {"name": "sensibilidad_pesos", "type": "FLOAT64", "mode": "REQUIRED"},
    {"name": "sensibilidad_alta", "type": "BOOL", "mode": "NULLABLE"},
    {"name": "factor_sensibilidad", "type": "FLOAT64", "mode": "NULLABLE"},
    {"name": "superficies", "type": "RECORD", "mode": "REPEATED", "fields": [
        {"name": "plataforma", "type": "STRING", "mode": "REQUIRED"},
        {"name": "peso", "type": "FLOAT64", "mode": "REQUIRED"},
        {"name": "peso_es_juicio", "type": "BOOL", "mode": "REQUIRED"},
        {"name": "puntaje", "type": "FLOAT64", "mode": "NULLABLE"},
        {"name": "respuestas", "type": "INT64", "mode": "REQUIRED"},
    ]},
]

DETALLE_SCHEMA: list[dict] = [
    {"name": "dimension_id", "type": "STRING", "mode": "REQUIRED"},
    {"name": "presencia_efectiva", "type": "FLOAT64", "mode": "REQUIRED"},
    {"name": "prominencia", "type": "FLOAT64", "mode": "NULLABLE"},
    {"name": "superficies", "type": "RECORD", "mode": "REPEATED", "fields": [
        {"name": "plataforma", "type": "STRING", "mode": "REQUIRED"},
        {"name": "presencia_efectiva", "type": "FLOAT64", "mode": "NULLABLE"},
        {"name": "prominencia", "type": "FLOAT64", "mode": "NULLABLE"},
    ]},
]

DESCRIPCIONES_COMPARABLE: dict[str, str] = {
    "dimension_id":
        "Identidad: sha256(run_id|matcher_version|escenario_pesos|"
        "formula_version|dimension|brand_id|category_id). Las cuatro claves "
        "del grano más de dónde salieron los datos y con qué cuentas. Es "
        "también la FK a la tabla de detalle de cada dimensión.",
    "run_id": "Corrida sobre la que se calculó. " + _GRANO,
    "matcher_version":
        "PREDICADO OBLIGATORIO en cualquier agregación. Versión de C10 con "
        "la que se calculó; varias conviven a propósito para compararlas.",
    "escenario_pesos":
        "PREDICADO OBLIGATORIO en cualquier agregación. " + _GRANO +
        "Conviven varios escenarios de pesos (A a E), así que quien no "
        "filtre ve cada marca una vez por escenario poblado — error ruidoso "
        "y no latente.",
    "formula_version":
        "PREDICADO OBLIGATORIO en cualquier agregación. Formato compuesto "
        "'<nombre>+f-<huella>'. La huella es el sha256 de TODO lo que mueve "
        "el número (corpus, tramos, regla de empate, pesos, redondeo) y se "
        "DERIVA del objeto que calcula, no se escribe a mano. Dos fórmulas "
        "conviven en la tabla sin pisarse porque el rótulo está adentro del "
        "dimension_id.",
    "confianza_umbral":
        "PREDICADO OBLIGATORIO en cualquier agregación. Nivel de confianza "
        "('68'|'90'|'95') con el que se midió el piso de ruido que separa "
        "empates. ESTÁ ADENTRO DEL dimension_id porque determina "
        "umbral_empate_categoria y, por ahí, posicion_categoria, "
        "empatada_con y percentil_en_categoria. Sin él, poblar al 90 % y "
        "después al 95 % daría filas con el MISMO id y ranking distinto: el "
        "MERGE las pisaría y nadie podría decir qué vara se usó. Dos niveles "
        "conviven en la tabla sin pisarse, igual que dos fórmulas. "
        "'sin_margen' en las fórmulas de puesto estricto (vis-f4; conf-f4 y "
        "siguientes; rec-f2 y siguientes): no hay piso de ruido.",
    "supresiones_version":
        "'sup-<n>+<sha12 del CONTENIDO>' del conjunto de supresiones humanas "
        "de alcance 'aparicion' vigente al calcular. NULL en las filas "
        "anteriores a la feature. PREDICADO OBLIGATORIO en cuanto exista una "
        "supresión. Entra en dimension_id SOLO cuando el conjunto NO está "
        "vacío: una fila calculada sin supresiones y una calculada antes de "
        "que existieran son el mismo número con el mismo insumo, y meter el "
        "rótulo del conjunto vacío en el hash habría cambiado la identidad de "
        "3.416 filas ya escritas —conteo de dimension_marca al 2026-10-06— "
        "sin que ningún número se moviera. En cuanto "
        "hay UNA supresión, el número cambia y la identidad cambia con él. "
        "OJO: las supresiones de alcance 'alias' y 'par' NO están acá — esas "
        "viajan dentro de matcher_version, porque corrigen el extractor. "
        "Filtrar por ellas además de por esta columna descontaría dos veces.",
    "calculado_at":
        "Cuándo se calculó. SE REESCRIBE cuando se recalcula: es un cálculo "
        "derivado y la corrida sigue creciendo.",
    "dimension":
        "PREDICADO OBLIGATORIO. " + _GRANO + "Cuál de las siete dimensiones "
        "es esta fila. El mapa: " + DIM.descripcion_del_indice(),
    "dimensiones_del_indice":
        "Cuántas dimensiones tiene el índice completo. Una consulta suelta "
        "tiene que poder decir cuánto del índice está viendo.",
    "zona":
        "'publica' | 'privada'. NO es un permiso: es una propiedad del "
        "CONTENIDO, y por eso viaja como columna en vez de vivir como una "
        "lista de dimensiones que cada consumidor tenga que conocer. La "
        "vista `" + VISTA_PUBLICA + "` se define por esta columna "
        "(WHERE zona = 'publica') y no enumerando dimensiones: si una cambia "
        "de clase, la vista se mantiene sola. Por qué cada zona es lo que "
        "es — " + DIM.motivo_de_zona(),
    "brand_id": "Marca. " + _GRANO,
    "nombre": "Nombre canónico de la marca, para mostrar. Sale del YAML del "
              "universo, no del texto de las respuestas.",
    "category_id":
        "Categoría contra la que se rankea esta fila. " + _GRANO +
        "⚠️ **ES CLAVE Y NO ATRIBUTO.** Una marca puede competir en varias "
        "categorías (D42: Colun está en lácteos y en alimentos) y tiene una "
        "fila por cada una. CONSECUENCIA: un AVG o un COUNT suelto sobre "
        "esta tabla CUENTA DOBLE a las marcas multi-categoría. Para contar "
        "marcas: COUNT(DISTINCT brand_id). Para promediar un puntaje de "
        "dimensión de marca: promediar primero por (brand_id, dimension, "
        "escenario_pesos).",
    "categoria_marcas":
        "Cuántas marcas compiten en esta categoría. Hay que mostrarlo junto "
        "a la posición: '1º de 11' dice algo que '1º' no dice.",
    "puntaje":
        "Puntaje de ESTA dimensión. LA ESCALA DEPENDE DE LA DIMENSIÓN (D57): "
        "0–100 en Visibilidad, que mide un hecho (aparecer); −100 a 100 en "
        "las de juicio con signo (Confiabilidad desde formula_version "
        "conf-f2: el negativo resta; las filas conf-f1 siguen en 0–100). "
        "POR ESO NO ES COMPARABLE ENTRE DIMENSIONES: un 50 de Visibilidad y "
        "un 50 de Confiabilidad están en escalas distintas; se leen juntos, "
        "no se restan ni se promedian. Tampoco es comparable entre "
        "categorías, porque está confundido con el tamaño de la categoría: "
        "para eso está percentil_en_categoria. UN CERO ES UN CERO MEDIDO, NO "
        "UN DATO FALTANTE; en una dimensión con signo puede ser «no la "
        "nombran» o «la nombran sin juicio»: leerlo junto a Visibilidad.\n\n"
        "⚠️ EN LAS DIMENSIONES DE NIVEL MARCA (D4–D7) ESTE VALOR SE REPITE "
        "entre las categorías de una misma marca, y solo cambian las "
        "columnas de ranking. No es redundancia: el puntaje es propiedad de "
        "(marca, dimensión, escenario) y el ranking es propiedad del "
        "universo contra el que se compara.",
    "posicion_categoria":
        "Posición 1-based dentro de la categoría, estilo deportivo (1,1,3…). "
        "El empate YA ESTÁ RESUELTO acá. NO SIRVE PARA COMPARAR DOS "
        "MEDICIONES: una marca puede cambiar de puesto moviéndose menos que "
        "el piso de ruido de su categoría, porque cruza la frontera de un "
        "grupo de empate en vez de moverse. Para seguir un cambio hay que "
        "comparar puntaje contra umbral_empate_categoria, que vive en la "
        "tabla de detalle de la dimensión. Con puesto estricto (vis-f4; "
        "conf-f4 y siguientes; rec-f2 y siguientes) el puesto sigue el "
        "puntaje y solo comparten puesto "
        "los puntajes idénticos (1, 1, 3).",
    "empatada_con":
        "brand_ids que comparten posicion_categoria con esta fila, en ESTA "
        "categoría. Simétrico. Viaja resuelto para que nadie tenga que "
        "reaplicar el umbral aguas abajo. Con puesto estricto (vis-f4; "
        "conf-f4 y siguientes; rec-f2 y siguientes) son solo las marcas con "
        "el MISMO puntaje "
        "publicado: no hay empate por ruido.",
    "percentil_en_categoria":
        "Percentil de Hazen (n−rango+0,5)/n dentro de LA CATEGORÍA: n es "
        "categoria_marcas, no el universo. Usa el RANGO MEDIO del grupo de "
        "empate, así que promedia 50,00 exacto por identidad algebraica.\n\n"
        "SE LLAMA ASÍ Y NO 'percentil_global' A PROPÓSITO: el nombre viejo "
        "afirmaba un universo que no es el que se midió, y está en baja en "
        "la tabla anterior justamente por eso. Revivirlo acá sería repetir "
        "el defecto en una tabla nueva.",
    "respuestas":
        "Cobertura: sobre cuántas respuestas se calculó esta fila. Depende "
        "de la dimensión y de la fórmula, no es constante entre dimensiones.",
    "umbral_empate_categoria":
        "Piso de ruido de ESTA categoría al nivel confianza_umbral, medido "
        "sobre la misma matcher_version y la MISMA fórmula que el puntaje, y "
        "con el mismo cálculo. Dos marcas separadas por menos que esto son "
        "indistinguibles. ES LA VARA PARA COMPARAR DOS MEDICIONES, y lo que "
        "hace interpretable a posicion_categoria. NO ES EL MISMO ENTRE "
        "DIMENSIONES: cada una lo mide sobre su propio corpus, y el de "
        "Confiabilidad (1.3) es más ancho que el de Visibilidad (1.1). "
        "NULL con puesto estricto (vis-f4; conf-f4 y siguientes; rec-f2 y "
        "siguientes): no hay margen.",
    "sensibilidad_pesos":
        "Rango del puntaje entre los escenarios de pesos A, B, C y D (E no "
        "entra en el rango). ES "
        "PROPIEDAD DE (brand_id, dimension, category_id) Y NO DE LA FILA: se "
        "mide ENTRE escenarios, así que vale lo mismo en todas las filas de "
        "escenario de un par (categoría, marca). Se repite a propósito, para que una consulta filtrada "
        "por el escenario vigente no tenga que ir a buscarlo a otro lado.",
    "sensibilidad_alta":
        "sensibilidad_pesos > factor_sensibilidad × umbral_empate_categoria. "
        "ES UNA COMODIDAD PARA FILTRAR, no un dato nuevo: los tres términos "
        "viajan en esta misma fila, así que quien quiera otro corte lo "
        "recalcula sin repoblar. La señal continua es sensibilidad_pesos. "
        "NULL sin umbral (vis-f4; conf-f4 y siguientes; rec-f2 y "
        "siguientes).",
    "factor_sensibilidad":
        "Cuántas veces el umbral de su categoría tiene que moverse una marca "
        "entre los cuatro escenarios para marcarla como sensible. El "
        "criterio es RELATIVO A LA CATEGORÍA a propósito: 10 puntos pesan "
        "distinto donde el piso es 3,6 que donde es 9,5 — los extremos "
        "medidos del umbral al 90 % (3,56 a 9,54, MEDIDO 2026-10-06 sobre "
        "visibilidad_marca con matcher_version='alias-v2'). Viaja como "
        "columna "
        "y NO entra en dimension_id, a diferencia de confianza_umbral: "
        "cambiarlo no cambia ninguna medición, solo el corte de una bandera "
        "derivada que esta misma fila permite recomputar. NULL sin umbral "
        "(vis-f4; conf-f4 y siguientes; rec-f2 y siguientes).",
    "superficies":
        "Apertura por superficie: el puntaje que cada una da por su cuenta. "
        "Es lo que hace accionable la ficha — 80 % en una superficie y 10 % "
        "en otra es un problema distinto a 45 % en todas.",
    "superficies.plataforma":
        "Una de las seis superficies medidas: chatgpt, claude, copilot, "
        "gemini, google_ai_mode, perplexity.",
    "superficies.peso":
        "Peso normalizado de esta superficie en el escenario de esta fila "
        "(suman 1).",
    "superficies.peso_es_juicio":
        "TRUE significa que ese peso NO SALE DE UNA MEDICIÓN. Desde D48 es "
        "FALSE en las seis: la encuesta de uso de plataformas (ver "
        "`scoring/pesos.py`) midió Google AI Mode, que era el único por juicio.",
    "superficies.puntaje":
        "Puntaje que da esta superficie por su cuenta, sin ponderar, en la "
        "escala de la dimensión de la fila (0–100 en Visibilidad; −100 a 100 "
        "en las de juicio con signo, como Confiabilidad conf-f2). NULL "
        "cuando la marca no tiene ninguna observación que cuente en esta "
        "superficie (todas sus menciones neutrales o pendientes): no es un "
        "0, es que no hay número.",
    "superficies.respuestas":
        "Cobertura de esta superficie.",
}

DESCRIPCIONES_DETALLE: dict[str, str] = {
    "dimension_id":
        "FK a dimension_marca.dimension_id, 1 a 1. Misma identidad: las dos "
        "tablas se unen por esta columna y nada más. LLEVA LA DIMENSIÓN "
        "ADENTRO, así que varias dimensiones conviven en esta tabla sin "
        "mezclarse: para filtrar por una, el predicado va en la comparable.",
    "presencia_efectiva":
        "0–100. Porcentaje de respuestas donde la marca aparece Y ESA "
        "APARICIÓN CUENTA. NO es 'porcentaje donde aparece': con la tabla de "
        "tramos de D49, una mención más allá de los mil caracteres suma 20 "
        "puntos de visibilidad y CERO de presencia. El nombre viejo "
        "('presencia') afirmaba algo falso.",
    "prominencia":
        "Qué tan arriba sale cuando sale. DERIVADA: "
        "puntaje / presencia_efectiva × 100, así que "
        "presencia_efectiva × prominencia / 100 = puntaje exacto (D27). "
        "⚠️ NO ESTÁ ACOTADA A 100: una marca que aparece dentro de los mil "
        "caracteres en pocas respuestas y más allá en muchas tiene puntaje > "
        "presencia_efectiva. Es consecuencia aritmética de D49 + D27. NULL "
        "cuando presencia_efectiva = 0. En las dimensiones con signo "
        "(Confiabilidad conf-f2) lleva el signo del puntaje, porque "
        "presencia_efectiva no lo lleva.",
    "superficies":
        "Presencia y prominencia por superficie. El puntaje por superficie "
        "está en la tabla comparable; acá va solo lo propio de esta "
        "anatomía.",
    "superficies.plataforma": "Una de las seis superficies medidas.",
    "superficies.presencia_efectiva":
        "Presencia efectiva sobre las respuestas de esta superficie. Con el "
        "corpus de un solo reactivo y 3 repeticiones solo toma 4 VALORES "
        "POSIBLES (0, 33,3, 66,7, 100) contra los 7 de antes, salvo donde la "
        "regla de empate por lista promedia dentro de un grupo y produce "
        "valores intermedios. Dos marcas separadas por una sola respuesta "
        "quedan al DOBLE de distancia que antes. NULL cuando el puntaje de "
        "la superficie es NULL (sin observaciones que cuenten).",
    "superficies.prominencia":
        "Qué tan arriba sale en esta superficie cuando sale. NULL si no "
        "aparece en ninguna.",
}

CLUSTERING_COMPARABLE = ["run_id", "dimension", "category_id"]


def _schema_api(campos, descripciones, prefijo=""):
    out = []
    for f in campos:
        g = {**f, "description": descripciones[f"{prefijo}{f['name']}"]}
        if f["type"] == "RECORD":
            g["fields"] = _schema_api(f["fields"], descripciones,
                                      f"{prefijo}{f['name']}.")
        out.append(g)
    return out


def schema_comparable() -> list[dict]:
    return _schema_api(COMPARABLE_SCHEMA, DESCRIPCIONES_COMPARABLE)


def schema_detalle() -> list[dict]:
    return _schema_api(DETALLE_SCHEMA, DESCRIPCIONES_DETALLE)


#: Qué identifica una fila, en una línea, para que el DDL lo diga y no haya
#: que deducirlo del nombre de la tabla.
GRANO_COMPARABLE = (
    "GRANO: una fila por (brand_id, dimension, escenario_pesos, category_id) "
    "y corrida. LA CATEGORIA ES CLAVE, NO ATRIBUTO: una marca que compite en "
    "3 categorias tiene 3 filas por dimension y escenario - con las 5 "
    "dimensiones publicas, 15 filas donde el modelo viejo tenia 1. Un acceso "
    "que toma la primera fila devuelve una categoria arbitraria. Un AVG o un "
    "COUNT suelto cuenta doble a las marcas multi-categoria: para contar "
    "marcas, COUNT(DISTINCT brand_id). matcher_version, escenario_pesos y "
    "formula_version son PREDICADO OBLIGATORIO.")

GRANO_DETALLE = (
    "GRANO: una fila por fila de " + TABLA_COMPARABLE + ", unida por "
    "dimension_id. SE NOMBRA POR LA ANATOMIA Y NO POR LA DIMENSION: presencia "
    "efectiva y prominencia son lo que produce CUALQUIER dimension medida por "
    "quien aparece y en que parte del texto aparece. Hoy conviven aca D1 "
    "Visibilidad (1.1) y D2 Confiabilidad (1.3), que comparten maquinaria y "
    "por lo tanto anatomia; dimension_id ya las distingue, asi que clonar la "
    "tabla por dimension habria sido dos esquemas identicos. Una dimension "
    "con OTRA anatomia tendra su propia tabla de detalle.")


def _lit(texto: str) -> str:
    """Literal SQL de BigQuery para una descripción.

    Forma cruda, y se RECHAZA lo que no entre tal cual en vez de escapar: una
    descripción que necesita escapes es una que alguien va a leer mal en la
    consola, y el DDL de estas tablas lo lee gente.
    """
    if "'''" in texto or chr(92) in texto:
        raise ErrorIndice(
            "una descripción de columna no puede traer comillas triples ni "
            "barra invertida: se leería escapada en la consola")
    return "r'''" + texto + "'''"


def migrar_schema(client, project: str, dataset: str, *,
                  dry_run: bool = True) -> list[str]:
    """Lleva `dimension_marca` viva al schema declarado, **sin tocar filas**.

    Reusa la guarda de `ranking_bq.migrar_schema` en vez de escribir una
    segunda: lo que vale ahí es la verificación —ningún campo existente
    cambia de nombre, tipo, modo ni posición dentro de un STRUCT— y no el
    schema concreto. Un `ALTER TABLE ADD COLUMN` suelto no la tiene.

    Agregar una columna no reescribe filas: las **3.416** que ya están quedan
    con `supresiones_version` en NULL, que es el valor con significado
    declarado («se calculó antes de que las supresiones existieran») y no un
    hueco.
    """
    from segunlaia.scoring.ranking_bq import migrar_schema as _migrar
    return _migrar(client, project, dataset, TABLA_COMPARABLE,
                   dry_run=dry_run, schema=schema_comparable())


def _ddl(project: str, dataset: str, tabla: str, campos: list[dict],
         cluster: list[str] | None, descripcion: str) -> str:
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
    cols = ",\n".join(f"  {f['name']} {tipo(f)}" for f in campos)
    sql = (f"CREATE TABLE IF NOT EXISTS `{project}.{dataset}.{tabla}` (\n"
           f"{cols}\n)")
    if cluster:
        sql += f"\nCLUSTER BY {', '.join(cluster)}"
    return sql + f"\nOPTIONS(description={_lit(descripcion)})"


def ddl_comparable(project: str, dataset: str) -> str:
    return _ddl(project, dataset, TABLA_COMPARABLE, COMPARABLE_SCHEMA,
                CLUSTERING_COMPARABLE, GRANO_COMPARABLE)


def ddl_detalle(project: str, dataset: str) -> str:
    return _ddl(project, dataset, TABLA_DETALLE, DETALLE_SCHEMA, None,
                GRANO_DETALLE)


def ddl_vista_publica(project: str, dataset: str) -> str:
    """La vista pública, **definida por el atributo**.

    `SELECT *` a propósito: una lista de columnas acá sería una copia más del
    schema que se desincroniza en cuanto entre una columna nueva, y la vista
    no filtra columnas — filtra FILAS.
    """
    desc = ("Vista publica del indice: las dimensiones cuya columna zona es "
            "publica. SE DEFINE POR EL ATRIBUTO y no enumerando dimensiones, "
            "para que la politica de que es publico viva en un solo lugar y "
            "no se reimplemente en cada consulta; si una dimension cambia de "
            "clase, la vista se mantiene sola. " + GRANO_COMPARABLE)
    return (f"CREATE OR REPLACE VIEW `{project}.{dataset}.{VISTA_PUBLICA}`\n"
            f"OPTIONS(description={_lit(desc)}) AS\n"
            f"SELECT * FROM `{project}.{dataset}.{TABLA_COMPARABLE}`\n"
            f"WHERE zona = 'publica'")


def fila_comparable(f: FichaMarca, clave: Clave, *, nombre: str,
                    calculado_at) -> dict:
    """Fila de `dimension_marca`. La clave la trae `Clave`, no parámetros
    sueltos: el `brand_id` y el `category_id` de la fila **son** los de la
    identidad, y dos fuentes pueden divergir."""
    if f.brand_id != clave.brand_id:
        raise ErrorIndice(
            f"la ficha es de {f.brand_id!r} y la clave de {clave.brand_id!r}")
    if f.category_id != clave.category_id:
        raise ErrorIndice(
            f"la ficha es de la categoría {f.category_id!r} y la clave de "
            f"{clave.category_id!r}")
    d = DIM.por_clave(clave.dimension)
    dec = clave.formula.decimales
    return {
        **clave.columnas(),
        "calculado_at": calculado_at.isoformat(),
        "dimensiones_del_indice": DIM.DIMENSIONES_DEL_INDICE,
        "zona": d.zona.nombre,
        "nombre": nombre,
        "categoria_marcas": f.categoria_marcas,
        "puntaje": round(f.visibilidad, dec),
        "posicion_categoria": f.posicion_categoria,
        "empatada_con": list(f.empatada_con),
        "percentil_en_categoria": round(f.percentil_en_categoria, dec),
        "respuestas": f.respuestas,
        "umbral_empate_categoria": (
            None if f.umbral_empate_categoria is None
            else round(f.umbral_empate_categoria, dec)),
        "sensibilidad_pesos": round(f.sensibilidad_pesos, dec),
        "sensibilidad_alta": f.sensibilidad_alta,
        "factor_sensibilidad": (None if f.umbral_empate_categoria is None
                                else float(FACTOR_SENSIBILIDAD)),
        "superficies": [{
            "plataforma": s.plataforma, "peso": round(s.peso, 6),
            "peso_es_juicio": s.peso_es_juicio,
            "puntaje": (None if s.visibilidad is None
                        else round(s.visibilidad, dec)),
            "respuestas": s.respuestas,
        } for s in f.superficies],
    }


def fila_detalle(f: FichaMarca, clave: Clave) -> dict:
    dec = clave.formula.decimales
    return {
        "dimension_id": clave.dimension_id,
        "presencia_efectiva": round(f.presencia_efectiva, dec),
        "prominencia": None if f.prominencia is None
                       else round(f.prominencia, dec),
        "superficies": [{
            "plataforma": s.plataforma,
            "presencia_efectiva": (None if s.presencia_efectiva is None
                                   else round(s.presencia_efectiva, dec)),
            "prominencia": None if s.prominencia is None
                           else round(s.prominencia, dec),
        } for s in f.superficies],
    }
