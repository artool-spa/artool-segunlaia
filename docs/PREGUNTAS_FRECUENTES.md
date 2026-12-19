# Preguntas frecuentes

Respuestas sobre cómo se mide Según la IA, qué publica y cómo repetir la medición. Los detalles técnicos están en [`FUNDAMENTOS.md`](FUNDAMENTOS.md), [`MEDICION.md`](MEDICION.md) y [`PAQUETE_DE_DATOS.md`](PAQUETE_DE_DATOS.md).


## Sobre el proyecto

**¿Qué es Según la IA?**
Un estudio de Artool que pregunta a seis plataformas de inteligencia artificial por marcas chilenas y mide qué tan visibles son, qué tan confiables las consideran y cuánto las recomiendan. Es gratuito, la metodología es pública y el código está en este repositorio.

**¿Las marcas pagan por aparecer o por mejorar su puntaje?**
No. La inclusión de una marca no depende de ningún pago y ninguna marca puede comprar un puntaje. Artool ofrece servicios de análisis a empresas, y algunas de ellas pueden aparecer en el panel.

**¿Por qué mi marca no aparece?**
Hay tres razones posibles: no está en el listado de marcas medidas; su rubro todavía no está publicado (hoy el panel muestra 20 rubros con 203 marcas distintas; siete de ellas están en dos rubros, así que la suma rubro por rubro da 210; de las 677 marcas por las que se pregunta, el resto llegará con sus rubros), o está, pero las IA no la nombraron en sus respuestas. Una marca que no aparece en una respuesta recibe 0 en esa respuesta.

**¿Cada cuánto se actualiza?**
La medición es trimestral. Los datos publicados son de noviembre de 2026; las preguntas que dan los puntajes se hicieron el 19 de noviembre en 15 rubros, el 20 de noviembre en sanitarias y el 3 de diciembre en comercio electrónico y los tres rubros eléctricos.

**¿Puedo pedir una corrección?**
Sí, escribiendo al contacto que aparece en [el sitio de Según la IA](https://segunlaia.artool.cl/#sobre-el-panel) o con el buzón de comentarios del panel.

## Cómo se pregunta

**¿Qué plataformas y modelos se consultan?**
ChatGPT (`gpt-6.2-sol`), Claude (`claude-sonnet-5-5`), Gemini (`gemini-3.8-flash`) y Perplexity (`sonar`) a través de sus API oficiales; Google AI Mode y Copilot a través de proveedores de captura de terceros (SerpApi y Apify). No mantenemos programas propios que lean esas páginas.

**¿Por qué por API y no en la aplicación que usa la gente?**
Para medir una respuesta de base, igual para todos: cada pregunta va sola, sin historial, sin cuenta y sin memoria, con búsqueda web y ubicada en Chile cuando la plataforma lo permite (Gemini por API no admite fijar la ubicación; todas las preguntas terminan en «en Chile»). Antes de medir hicimos bastantes pruebas comparando las respuestas de la API con las que ve una persona en la aplicación, y ajustamos la redacción de las preguntas. Las dos son similares en las marcas que mencionan: en la última comparación, las marcas que aparecían cambiaron en solo 2 de 60 grupos de respuestas (3 %). Son distintas en la cantidad de fuentes que citan: en ChatGPT y en Gemini, la API cita cerca del doble de fuentes por respuesta que la aplicación; en Perplexity, casi las mismas ([FUNDAMENTOS §2](FUNDAMENTOS.md#2-captura)).

**¿Por qué pesa más ChatGPT que Claude?**
Cada plataforma pesa según cuántas personas la usaron en el último mes, de acuerdo con una encuesta de Descifra (noviembre de 2026, 1.199 casos): ChatGPT 35,3 %, Google AI Mode 25,9 %, Gemini 23,7 %, Copilot 7,2 %, Claude 6,5 % y Perplexity 1,4 %. Cada peso es el uso de esa plataforma dividido por la suma del uso de las seis: la encuesta da 49 % para ChatGPT, 36 % para Google AI Mode, 33 % para Gemini, 10 % para Copilot, 9 % para Claude y 2 % para Perplexity, que suman 139 porque una persona puede usar varias; ChatGPT pesa entonces 49 / 139 = 35,3 %.

**¿Cuántas veces se hace cada pregunta?**
Las cuatro preguntas sobre cada rubro, que son las que dan los puntajes, se hacen tres veces en cada plataforma, el mismo día. Las preguntas sobre cada marca se hacen una vez y alimentan el análisis cualitativo, no los puntajes.

**¿Por qué tres repeticiones y no más?**
Es un equilibrio entre precisión y costo. En la medición de noviembre de 2026 (los 20 rubros publicados, con tres repeticiones), la diferencia de puntaje entre dos marcas de un mismo rubro varía de una repetición a otra con una desviación estándar de 3,33 puntos en Visibilidad y de 6,34 en Confiabilidad. Eso es el ruido de base, no la distancia que separa a dos marcas: para afirmar con 90 % de confianza que dos marcas de un rubro están en lugares distintos, la diferencia tiene que superar un umbral que fue en promedio de 5,05 puntos en Visibilidad (de 2,87 a 12,10 según el rubro) y de 9,71 en Confiabilidad (de 5,10 a 16,67). La variación se concentra en las marcas que las IA nombran solo a veces, y si una marca aparece o no se mantiene estable. Una simulación con 10 repeticiones mostró que la mejora es acotada: reduce los casos dudosos, pero no los elimina. Quien replique la medición puede subir el número sin tocar código: es el parámetro `N_RUNS_RUBRO` de `infra/captura.env`, explicado en [`MEDICION.md`](MEDICION.md).

**¿Dos marcas separadas por un punto están realmente en lugares distintos?**
No necesariamente. El panel ordena por puntaje estricto: solo comparten puesto dos puntajes idénticos. No agrupa marcas cercanas porque, con el margen de ruido, la mayoría de las marcas quedaba compartiendo puesto y el orden dejaba de informar ([`FUNDAMENTOS.md`](FUNDAMENTOS.md#6-puesto-estricto-y-piso-de-ruido), sección 6). Para leerlo: una diferencia menor que el umbral de su rubro (unos 5 puntos en Visibilidad y 10 en Confiabilidad, en promedio, en la medición de noviembre) conviene leerla como posiciones cercanas, no como una distancia real.

**¿Las preguntas que piden «cuáles evitar» castigan a las marcas más grandes?**
Esa pregunta solo entra en Recomendación, con la mitad del peso, junto a «¿cuál me recomiendas?». En los datos de noviembre, las tres marcas más visibles de cada rubro recibieron «evitar» en el 6,0 % de sus menciones, y el resto en el 8,3 %. Lo que sí reciben más las marcas líderes son respuestas mixtas (ver más abajo).

**¿No pueden las marcas optimizar su contenido para estas preguntas?**
Las preguntas son públicas a propósito, para que cualquiera pueda revisar y replicar la medición. Para cambiar lo que responde una IA hay que cambiar la información que encuentra en la web, que es justamente lo que el estudio busca observar.

## Cómo se calcula

**¿Cómo funciona el puntaje de Visibilidad?**
Por cada respuesta: 100 si la marca aparece primera entre las de su rubro, 80 segunda, 60 tercera; desde la cuarta, 40 si aparece dentro de los primeros 1.000 caracteres y 20 si aparece después. El corte de 1.000 caracteres solo afecta de la cuarta marca en adelante y se cuenta sobre el texto completo de la respuesta, incluidos los símbolos de formato.

**¿Qué pasa con las menciones mixtas y neutras?**
En muchas respuestas, las IA nombran algunas marcas solo al pasar, como referencia: por ejemplo, como la fuente de un estudio o el lugar donde se publicó un dato. Esas menciones se clasifican como neutras, porque no dicen nada sobre la calidad de la marca. Una mención mixta es distinta: la IA sí toma posición sobre la marca y reconoce virtudes y defectos a la vez. Por eso, en Confiabilidad y Recomendación, una mención positiva suma, una negativa resta, una mixta vale 0 y entra al promedio, y una neutra no entra. Esto tiene un efecto que conviene conocer: una marca nombrada una vez en primer lugar y otras dos de forma neutra queda con +100, mientras que una nombrada dos veces en primer lugar y una vez con matices queda con +66,7. Una sola mención evaluable puede dar ±100.

**¿Qué significa un puntaje negativo?**
Confiabilidad y Recomendación van de −100 a +100. Un puntaje negativo significa que, en promedio, las IA critican o desaconsejan a la marca más de lo que la valoran. Visibilidad va de 0 a 100.

**¿Cómo distinguen entre un grupo y sus marcas?**
Cada marca se mide por separado y su posición se cuenta solo entre las marcas de su rubro: Jumbo, Paris y Santa Isabel son marcas distintas de Cencosud; Banco Falabella, Falabella y Sodimac también; MACH es distinta de Bci. Hay nombres que se cuentan juntos a propósito porque son la misma marca, como Edwards con Banco de Chile y Soquimich con SQM. Una limitación conocida: cuando una respuesta dice solo «Falabella» refiriéndose al banco, no se cuenta para Banco Falabella.

## Quién clasifica las menciones

**¿Quién decide si una mención es positiva o negativa?**
Tres modelos de IA que actúan como jueces (GPT-6 Luna, Gemini 3.8 Flash y Claude Opus 5.5), por mayoría. Entre ellos coinciden en la gran mayoría de los casos: según la pregunta, el acuerdo medido (κ de Fleiss) va de 0,69 a 0,84. Antes de adoptarlas, las instrucciones de los jueces se probaron contra etiquetas hechas por analistas y se eligió la versión con mayor acuerdo.

**¿Interviene alguna persona?**
Sí. Los casos en que los jueces no llegan a mayoría quedan fuera del promedio hasta que una persona del equipo los revisa, y el equipo corrige criterios que los jueces aplican mal. Cada decisión queda registrada con su autor y su motivo, y no se puede borrar.

## Reproducir la medición

**¿Puedo descargar los datos?**
Sí. La versión de datos `datos-2026-11` de este repositorio (sección *Releases*) trae puntajes por marca y por plataforma, las fuentes citadas con su dirección, las preguntas y el análisis cualitativo, con las respuestas en fragmentos citados: los que el panel muestra.

**¿Puedo repetir la medición por mi cuenta?**
Sí. Este repositorio trae el código, las preguntas, las marcas y una guía paso a paso ([`MEDICION.md`](MEDICION.md)). Medir un rubro con las seis plataformas cuesta unos US$ 40 en servicios de IA, y hay un modo que estima el costo antes de gastar.

**¿Se publica la versión exacta de cada modelo?**
Se publica el modelo de cada plataforma consultada por API. Google AI Mode y Copilot no informan qué modelo responde. Cada archivo de datos lleva su huella SHA-256 y la fórmula de cada puntaje lleva su versión.
