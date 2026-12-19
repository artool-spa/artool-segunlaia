"""Supresiones humanas: qué se aplica al scoring y cómo entra en la huella.

**El problema.** Una persona confirma que una aparición no es la marca. Eso
saca la mención del cálculo y mueve la PRESENCIA, que está publicada. Hoy la
identidad de una fila del índice cubre `matcher_version`, `escenario_pesos`,
`formula_version` y `confianza_umbral` — **y no el conjunto de supresiones
vigentes**. Dos filas calculadas antes y después de una tanda de revisión
tendrían la misma identidad y distinto número. Este módulo agrega ese
conjunto a la identidad.

**Lo que NO pasa.** Las supresiones *no vencen* al cambiar el
matcher: `ancla_id` es `sha256(run_id|response_id|brand_id|pos_char)` y
deliberadamente **no** lleva `matcher_version`, justo para que el trabajo
humano sobreviva a un repoblado. Lo que sí pasa es peor y es silencioso: si la
mención **se mueve de offset** en una versión de alias nueva, el ancla es otra
y la supresión no la sigue — **un falso positivo confirmado vuelve a la vida y
nadie se entera**.

El alcance, y por qué la mitad del problema no es un problema
-------------------------------------------------------------

Cuando alguien confirma que «Santa María» dentro de «Clínica Santa María» no
es la UTFSM, no está juzgando *esa* aparición: está diciendo que el alias está
mal. Medido sobre las 2.179 sospechas de 1.2+1.3+1.4 — son **157 pares
(marca, forma)** y los **8 más grandes cubren 1.068, el 49 %**:

    lider          «Líder»       307 apariciones en 53 categorías
    red-movilidad  «Red»         232 en 39
    uc             «UC»          111 en  4
    patagonia      «Patagonia»   110 en 13
    utfsm          «Santa María»  94 en  9

Si la supresión fuera siempre por aparición, el trabajo humano **no
generalizaría** y el próximo repoblado empezaría de cero.

Por eso la supresión lleva `alcance`:

* `alias` y `par` → **no se aplican como filtro de scoring.** Van al extractor
  como corrección de alias, y una corrección de alias cambia
  `matcher_version`, que **ya está en la identidad**. Para la mitad del
  volumen no hace falta nada nuevo.
* `aparicion` → el residuo genuinamente local. **Solo esto entra en
  `supresiones_version`.**

Y los dos mecanismos son **disjuntos por construcción**, que era la
preocupación real: lo que se arregla por alias no deja supresión, y lo que
queda como supresión es justamente lo que el alias no cubre. No hay dos
mecanismos tapando lo mismo.
"""
from __future__ import annotations

import datetime
import hashlib
from dataclasses import dataclass

ALCANCES: tuple[str, ...] = ("aparicion", "par", "alias")

#: Largo de la huella en hex, igual que `formula.LARGO_HUELLA`.
LARGO_HUELLA = 12


def aplica_al_scoring(alcance: str) -> bool:
    """¿Esta supresión filtra menciones en el cálculo?

    **Solo `aparicion`.** Existe como función y no como comparación suelta
    porque el modo de falla es que alguien filtre por `estado='confirmado'` a
    secas y aplique también las de alcance `alias` — que ya están aplicadas
    por el matcher corregido. Eso descontaría dos veces la misma corrección y
    el número saldría de menos sin que nada fallara.
    """
    if alcance not in ALCANCES:
        raise ValueError(f"alcance fuera de dominio: {alcance!r}")
    return alcance == "aparicion"


@dataclass(frozen=True)
class Supresiones:
    """El conjunto de supresiones vigente, **ya materializado**.

    **La clase existe para que el error del tercer requisito sea imposible,
    no para que esté prohibido.** El riesgo era: hashear el conjunto con una
    consulta y filtrar con otra, con lo que el rótulo describiría un conjunto
    y el número usaría otro — y las dos lecturas se verían bien por separado.
    BigQuery no da una transacción entre ellas.

    Acá el conjunto se lee **una sola vez** (`cargar`) y queda congelado en
    `anclas`. `huella` y `suprime` leen esa misma tupla, y **ninguno de los
    dos recibe un cliente**, así que no pueden volver a consultar aunque
    alguien quiera. El invariante es estructural, no de disciplina.
    """
    #: Ordenadas, para que la huella no dependa del orden de la consulta.
    anclas: tuple[str, ...]
    run_id: str
    leido_en: str

    def __post_init__(self) -> None:
        if list(self.anclas) != sorted(self.anclas):
            raise ValueError(
                "las anclas tienen que venir ordenadas: si no, la misma "
                "supresión produce dos huellas distintas según cómo haya "
                "salido la consulta")
        if len(set(self.anclas)) != len(self.anclas):
            raise ValueError("ancla repetida en el conjunto")

    @property
    def huella(self) -> str:
        """sha256 del CONTENIDO del conjunto, no de su tamaño.

        Un `COUNT(*)` colisiona: dos conjuntos distintos del mismo tamaño
        compartirían rótulo: un agregado igual no prueba un contenido igual.
        Y tiene que poder **achicarse**: un `rechazado` saca
        un ancla, así que no puede ser un contador que solo sube.
        """
        crudo = "|".join(self.anclas)
        return hashlib.sha256(crudo.encode("utf-8")).hexdigest()[:LARGO_HUELLA]

    @property
    def version(self) -> str:
        """El rótulo que viaja en la fila del índice, junto a
        `matcher_version` y `formula_version`."""
        return f"sup-{len(self.anclas)}+{self.huella}"

    def suprime(self, ancla_id: str) -> bool:
        """¿Esta mención está suprimida? Mira la MISMA tupla que se hasheó."""
        return ancla_id in self._indice

    @property
    def _indice(self) -> frozenset:
        return frozenset(self.anclas)

    def __len__(self) -> int:
        return len(self.anclas)


#: El conjunto vacío tiene su propia huella y **no es un caso especial**: una
#: corrida sin supresiones tiene que poder distinguirse de una con
#: supresiones, no compartir rótulo con ella.
def vacio(run_id: str) -> Supresiones:
    return Supresiones((), run_id,
                       datetime.datetime.now(datetime.timezone.utc).isoformat())


@dataclass(frozen=True)
class Rotacion:
    """Cuánto se movió el conjunto entre dos corridas.

    **Es la métrica que dice cuándo parar de parchar y arreglar de raíz**: si
    `supresiones_version` cambia mucho, estamos haciendo a mano lo que debería
    hacer el matcher. Por eso se guarda en una bitácora y no se calcula al
    pasar.
    """
    entraron: int
    salieron: int
    estables: int

    @property
    def tasa(self) -> float:
        """Fracción del conjunto nuevo que no estaba antes."""
        total = self.entraron + self.estables
        return self.entraron / total if total else 0.0


def rotacion(anterior: Supresiones | None, actual: Supresiones) -> Rotacion:
    previas = set(anterior.anclas) if anterior else set()
    ahora = set(actual.anclas)
    return Rotacion(entraron=len(ahora - previas),
                    salieron=len(previas - ahora),
                    estables=len(ahora & previas))


# --------------------------------------------------------------------------
# SQL — lo único que habla con BigQuery
# --------------------------------------------------------------------------

def vigentes_sql(project: str, dataset: str,
                 tabla: str = "polaridad_revision") -> str:
    """Las supresiones vigentes que **aplican al scoring**.

    Tres cosas que el SQL tiene que decir y no se pueden dejar al que
    consulta:

    * `alcance = 'aparicion'` — las de `alias` y `par` ya están aplicadas por
      el matcher corregido; volver a filtrarlas descontaría dos veces.
    * la decisión **más reciente** por ancla — un `rechazado` posterior
      levanta una supresión, y tomar cualquiera de las dos filas daría el
      conjunto de otro día.
    * `ORDER BY ancla_id` — la huella no puede depender del orden en que
      BigQuery devolvió las filas.
    * **`run_id = @run_id`** — el conjunto se acota a la corrida que se está
      calculando. Sin esto, una supresión confirmada para la corrida B mueve
      la `supresiones_version` de la corrida A **sin mover ninguno de sus
      números**: `ancla_id` lleva `run_id` adentro, así que un ancla de B
      nunca matchea una mención de A. Es el rótulo moviéndose cuando la cifra
      no se mueve — el mismo modo de falla que dejar el conjunto vacío fuera
      del hash evita, en el lado opuesto y en este mismo módulo. Hoy no
      muerde porque hay una sola corrida; el producto es **trimestral**.
    """
    return f"""
SELECT ancla_id
FROM (
  SELECT ancla_id, estado, alcance
  FROM `{project}.{dataset}.{tabla}`
  WHERE run_id = @run_id
  QUALIFY ROW_NUMBER() OVER (PARTITION BY ancla_id
                             ORDER BY decidido_en DESC) = 1
)
WHERE estado = 'confirmado' AND alcance = 'aparicion'
ORDER BY ancla_id
"""


def cargar(client, project: str, dataset: str, run_id: str) -> Supresiones:
    """**La única puerta a BigQuery.** Lee una vez y congela.

    Todo lo demás —la huella, el filtro, la rotación— trabaja sobre el objeto
    que sale de acá. Si alguien quisiera re-consultar para filtrar, tendría
    que llamar de nuevo a esta función, y eso se ve en el código.
    """
    from google.cloud import bigquery
    filas = client.query(
        vigentes_sql(project, dataset),
        job_config=bigquery.QueryJobConfig(query_parameters=[
            bigquery.ScalarQueryParameter("run_id", "STRING", run_id)])
    ).result()
    anclas = tuple(r["ancla_id"] for r in filas)
    return Supresiones(anclas, run_id,
                       datetime.datetime.now(datetime.timezone.utc).isoformat())


# --------------------------------------------------------------------------
# Doble nombramiento: qué menciones cuentan para la corta
# --------------------------------------------------------------------------

#: Estados de `polaridad_revision` con los que una mención dudosa SÍ cuenta
#: para la marca corta: la persona dijo que sí es la marca (`rechazado` es el
#: rechazo de la sospecha). Todo lo demás —nadie decidió, `sospecha`, una
#: `retirada` (la persona se desdijo) o `confirmado` (dijo que no es la
#: marca)— NO cuenta.
ESTADOS_DONDE_LA_DUDOSA_CUENTA: frozenset[str] = frozenset({"rechazado"})


def cuenta_para_la_corta(dudosa_por: str | None,
                         estado_revision: str | None) -> bool:
    """¿Esta mención cuenta para SU marca (la corta)?

    Una mención sin `dudosa_por` cuenta siempre (la regla de las sospechas
    comunes, que siguen contando hasta que una persona las confirma, no
    cambia). Una dudosa **no cuenta mientras nadie decida**: el nombre largo
    ya cuenta con su propia aparición. Si la persona confirma que sí es la
    marca corta (`rechazado`), pasa a contar; si dice que no (`confirmado`),
    queda como estaba, con la larga.

    `estado_revision` es el de la vista (`NULL`/`sospecha`/`confirmado`/
    `rechazado`); una `retirada` llega aquí como `NULL` o `sospecha`.
    """
    if dudosa_por is None:
        return True
    return estado_revision in ESTADOS_DONDE_LA_DUDOSA_CUENTA


def menciones_que_cuentan_sql(project: str, dataset: str, *,
                              menciones: str = "menciones",
                              revision: str = "polaridad_revision",
                              respuestas: str = "raw_responses") -> str:
    """Subconsulta de las apariciones que cuentan (C11 § 1), **una por
    `(response_id, brand_id)`: la de menor `pos_char`**. Parámetros
    `@run_id` y `@matcher_version`; mismas columnas que
    `atribucion.apariciones_sql`.

    Es lo que leen el índice con `regla_atribucion`, la sensibilidad de pesos
    y el cálculo de anclas faltantes. Una decisión vigente «no es la marca»
    saca la aparición; una asignada por una persona entra; una dudosa sin
    decidir no entra.
    """
    from segunlaia.scoring.atribucion import apariciones_sql
    fuente = apariciones_sql(project, dataset, menciones=menciones,
                             revision=revision, respuestas=respuestas)
    return f"""(
  SELECT a.*
  FROM {fuente} a
  WHERE a.cuenta
  QUALIFY ROW_NUMBER() OVER (PARTITION BY a.response_id, a.brand_id
                             ORDER BY a.pos_char, a.ancla_id) = 1
)"""


def menciones_sin_regla_de_atribucion_sql(project: str, dataset: str, *,
                              menciones: str = "menciones",
                              revision: str = "polaridad_revision") -> str:
    """Lectura de las fórmulas sin regla de atribución (`vis-f2`, `conf-f2`):
    `menciones` de UNA `@matcher_version`, sin las dudosas que todavía no
    cuentan para la corta (`cuenta_para_la_corta`). Existe para reproducir
    esas fórmulas; las que tienen `regla_atribucion` leen
    `menciones_que_cuentan_sql`.

    * El ancla se calcula igual que `polaridad.ancla_id`:
      `sha256(run_id|response_id|brand_id|pos_char)` en hex minúscula.
    * La decisión vigente es la fila más reciente del ancla, sea cual sea su
      alcance, y una `retirada` se lee como «nadie decidió».
    * Con una versión sin supresión de solapes `dudosa_por` es siempre NULL y
      la subconsulta devuelve lo mismo que `menciones`. Pero **la columna
      tiene que existir**: por eso los lectores solo la usan con `alias-v6`.
    """
    cuentan = ", ".join(f"'{e}'" for e in sorted(ESTADOS_DONDE_LA_DUDOSA_CUENTA))
    return f"""(
  SELECT m.*
  FROM `{project}.{dataset}.{menciones}` m
  LEFT JOIN (
    SELECT ancla_id, IF(estado = 'retirada', NULL, estado) AS estado
    FROM `{project}.{dataset}.{revision}`
    WHERE run_id = @run_id
    QUALIFY ROW_NUMBER() OVER (PARTITION BY ancla_id
                               ORDER BY decidido_en DESC) = 1
  ) rv
    ON rv.ancla_id = TO_HEX(SHA256(CONCAT(
         m.run_id, '|', m.response_id, '|', m.brand_id, '|',
         CAST(m.pos_char AS STRING))))
  WHERE m.matcher_version = @matcher_version
    AND (m.dudosa_por IS NULL OR rv.estado IN ({cuentan}))
)"""
