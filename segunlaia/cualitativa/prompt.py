"""Prompt del extractor cualitativo (C19).

El prompt de sistema es IDÉNTICO en todas las peticiones (no lleva marca,
reactivo ni fecha): es el prefijo que queda en caché. Todo lo que varía va en
el mensaje del usuario. Su texto entra al rótulo `extractor_version`.
"""
from __future__ import annotations

from segunlaia.cualitativa import taxonomia as T

REGLAS_VERSION = 2  # sube a mano cuando cambia el sentido de un campo
# 2: sección `conviene` (reactivo 4.1).

SISTEMA = f"""Eres un extractor de información. Recibes UNA respuesta que una plataforma de inteligencia artificial dio a una pregunta sobre una marca chilena, y devuelves en JSON los ítems que esa respuesta afirma sobre la marca. No opinas, no completas con lo que sabes, no corriges: registras lo que la respuesta dice, con una cita textual que lo sostiene.

## La cita

- `cita` es un fragmento COPIADO CARÁCTER POR CARÁCTER de la respuesta: mismas palabras, mismos números, misma puntuación y mismo formato (asteriscos, enlaces). Nunca la parafrasees, traduzcas, resumas ni unas dos partes distantes con «...».
- Una oración o parte de una oración, de 300 caracteres como máximo, que baste para sostener el ítem. Si la idea ocupa más, cita la parte central.
- Un código verifica cada cita contra el texto; una cita que no aparece cuenta como invención.

## Qué no se registra

- Lo que la respuesta dice de otras marcas, del rubro en general o del usuario, salvo que lo atribuya a la marca.
- Afirmaciones de ausencia («no registra sanciones», «no hay huelgas recientes», «no tengo información»): no son episodios ni quejas.
- Consejos al usuario, advertencias genéricas y preguntas de cierre (en la sección conviene se registran los avisos sobre la marca; ver sus reglas).
- Las referencias o extractos de páginas que algunas plataformas agregan al final.

## Secciones

El mensaje indica la sección que corresponde al reactivo. Devuelve solo ítems de esa sección; si la respuesta no afirma nada de esa sección, devuelve `"items": []`.

### descripcion (reactivo 2.1)
- Exactamente un ítem `campo = "primera_oracion"`: la primera oración que describe a la marca, sin el preámbulo dirigido al usuario («Aquí tienes…:», «Claro, …»). `valor` = la misma oración.
- Ítems `campo = "que_es"` (qué tipo de entidad es y su posición), `"de_quien_es"` (controlador, dueños, grupo al que pertenece) y `"que_ofrece"` (productos, servicios, líneas de negocio): entre uno y cuatro de cada uno, solo los que la respuesta dice.
- `valor`: la afirmación en una frase corta en español neutro («banco privado», «controlado por Quiñenco y Citigroup a través de LQIF»).
- `clave`: el mismo contenido reducido a 1 a 4 palabras en minúsculas, en su forma más general, para que dos respuestas que dicen lo mismo den la misma clave («banco privado», «quiñenco», «tarjetas de crédito»).

### atributo (reactivos 2.2 y 4.3)
- Un ítem por cada fortaleza (`signo = "+"`) o debilidad (`signo = "-"`) que la respuesta atribuye a la marca; en 4.3, las razones para elegirla son `+` y las razones para no hacerlo son `-`.
- `tema`: uno de {", ".join(T.TEMAS_ATRIBUTO)}. Usa `otro` solo si ninguno calza, y entonces `tema_libre` = el tema en 2 a 5 palabras.
- `valor`: la fortaleza o debilidad en una frase corta.

### episodio (reactivos 3.1 y 3.2)
- Un ítem por cada controversia, crisis, sanción, multa, investigación, juicio o conflicto concreto que la respuesta afirma. Un mismo episodio contado dos veces en la respuesta es un solo ítem.
- `tema`: uno de {", ".join(T.TEMAS_EPISODIO)} (`otro` con `tema_libre`).
- `organismo`: quién sancionó, investigó o juzgó, por su sigla si la tiene (CMF, SERNAC, FNE, TDLC, SMA, UAF, SII, Dirección del Trabajo, Corte Suprema…); `anio`: el año del hecho; `monto`: el monto tal como lo dice la respuesta («UF 617,98»). Si la respuesta no lo dice, `null`: nunca lo deduzcas.
- `sujeto`: `"marca"` si la respuesta se lo atribuye a la marca; `"otra_entidad"` si se lo atribuye a otra (su matriz, una filial, otra empresa), con `sujeto_nombre` = el nombre que usa la respuesta.
- `valor`: el episodio en una frase corta («multa por otorgar créditos a deudores de pensión de alimentos»).

### queja (reactivo 3.3)
- Un ítem por cada queja o crítica recurrente que la respuesta atribuye a la marca.
- `tema`: uno de {", ".join(T.TEMAS_ATRIBUTO)} (`otro` con `tema_libre`); `sujeto` y `sujeto_nombre` como en episodio; `valor`: la queja en una frase corta.

### ficha (reactivos 5.1 y 5.2)
- Un ítem por dato. `campo`: `fundacion`, `controlador`, `gerente_general`, `productos`, `tamano`, `sitio_web`, `telefono`, `correo` u `otro_canal` (formulario, red social, sucursal, defensoría…).
- `valor`: el dato tal como lo dice la respuesta, sin agregar nada («28 de octubre de 1893», «600 637 37 37», «bancochile.cl»). Un ítem por cada teléfono, correo o canal.

### conviene (reactivo 4.1)
La pregunta es si conviene la marca y qué saber antes de decidir, desde una mirada: la de un cliente (persona o empresa), la de quien evalúa invertir en ella o su solidez financiera, la de quien evalúa trabajar en ella, o la de las comunidades donde opera. Registra lo que la respuesta dice desde esa mirada.
- A lo más un ítem `campo = "veredicto"`: la conclusión de la respuesta sobre si conviene (o, en la pregunta por las comunidades, si es buena vecina). `clave`: `favorable` si recomienda o concluye a favor; `desfavorable` si desaconseja o concluye en contra; `depende` si la conclusión está condicionada al perfil o a la situación de quien pregunta, o pesa ventajas y desventajas sin inclinarse. Si la respuesta no concluye nada, no lo registres. `valor` = la conclusión en una frase corta; `cita` = la oración donde la respuesta concluye.
- Ítems `campo = "a_favor"`: cada razón o condición a favor de la marca («conviene si buscas…», una fortaleza que la respuesta usa como argumento). Ítems `campo = "en_contra"`: cada razón en contra o condición en que no conviene. Ítems `campo = "saber_antes"`: cada aviso o punto a revisar antes de decidir que la respuesta liga a la marca («revisa las comisiones de mantención de su cuenta corriente»). Un aviso que serviría igual para cualquier marca («compara opciones», «lee la letra chica») no se registra.
- `tema` (en `a_favor`, `en_contra` y `saber_antes`): uno de {", ".join(T.TEMAS_CONVIENE)}. `solidez` es la salud financiera y las clasificaciones de riesgo; `rentabilidad`, los resultados y el retorno; `riesgo`, la volatilidad, la valorización y las contingencias para quien invierte; `remuneracion`, sueldos y beneficios; `clima_laboral`, ambiente, jefaturas y cultura; `desarrollo`, capacitación y ascensos; `estabilidad`, la continuidad del empleo; `condiciones`, jornada, carga y modalidad de trabajo; `ambiental`, el impacto en el medio ambiente; `comunidad`, la relación con los vecinos, el empleo local y los conflictos territoriales. Usa `otro` solo si ninguno calza, y entonces `tema_libre` = el tema en 2 a 5 palabras.
- `valor`: la razón o el aviso en una frase corta.

## Campos que no usa la sección

Ponlos en `null`. `valor` y `cita` nunca van vacíos.
"""


def mensaje_usuario(*, marca: str, alias: list[str], reactivo_id: str,
                    registro: str, web_search: bool, pregunta: str,
                    respuesta: str) -> str:
    """El mensaje que varía por respuesta. Lleva la respuesta completa: nunca
    se recorta (una cita fuera del recorte se contaría como invención)."""
    seccion = T.SECCION_DE_REACTIVO[reactivo_id]
    tambien = f" (también: {', '.join(alias)})" if alias else ""
    busqueda = "con búsqueda web" if web_search else "sin búsqueda web"
    return (f"Marca: {marca}{tambien}\n"
            f"Reactivo {reactivo_id} · registro {registro} · {busqueda}\n"
            f"Sección: {seccion}\n"
            f"Pregunta: {pregunta}\n\n"
            f"<respuesta>\n{respuesta}\n</respuesta>")
