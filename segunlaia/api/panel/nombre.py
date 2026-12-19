"""Cómo se llama este panel **en la pantalla**. Un solo lugar, a propósito.

Hoy se llama **Según la IA** y se muestra tal cual, sin «Panel» delante
(`<title>`, encabezado y gate de login).

**Por qué un solo lugar.** El nombre en pantalla ya cambió más de una vez.
Un nombre esparcido por la plantilla, el gate de login y el rótulo es un
nombre que se cambia en tres sitios y se olvida en el cuarto; acá se cambia
**una línea** y se mueve todo lo que el usuario ve, sin tocar un solo
estático.

**El alcance es estrecho y es intencional.** Esto NO renombra nada más: el
proyecto, el dataset de BigQuery, el repositorio, los módulos de Python, los
comentarios del código y los readmes **siguen siendo Según la IA**, que es el
nombre real del proyecto y el que usa el resto del equipo. Lo único que
cambia es el texto que lee quien mira el panel.

**El valor es el NOMBRE solo, no la frase.** El «Panel …» del encabezado y el
«índice …» del rótulo viven donde se escriben; acá vive la palabra. Así
cambiarlo es cambiar una palabra y no reescribir tres frases — y por lo mismo,
cambiar acá la frase («el índice de visibilidad de una empresa», por ejemplo) sería
salirse del contrato de este archivo: eso se decide y se escribe en
`vistas.rotulo` y en la plantilla, no acá.

Quien lo lea, que lo lea **a través del módulo** (`nombre.NOMBRE_DEL_PANEL`) y
no con un `from … import NOMBRE_DEL_PANEL`: la lectura tardía es lo que hace
que la propiedad «un solo lugar» se pueda comprobar en un test moviendo este
valor y mirando que se mueva TODO.
"""
from __future__ import annotations

NOMBRE_DEL_PANEL = "Según la IA"

# El hueco que la plantilla deja para que el servidor ponga el nombre. Se
# escribe así —y no con el nombre puesto— para que un `grep` del nombre sobre
# los estáticos tenga que dar CERO: si da algo, alguien lo escribió a mano y
# el próximo cambio lo va a dejar atrás. Hay un test que lo exige.
HUECO_EN_LA_PLANTILLA = "{{NOMBRE_DEL_PANEL}}"
