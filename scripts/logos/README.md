# Harvester de logos

Produce `data/brand_logos.yaml` y `assets/logos/` a partir de `data/brands.alpha.yaml`.

## Restaurar los logos al abrir un paquete por primera vez

Para ver un paquete existente no hace falta reconstruir el catálogo con las
trece etapas de más abajo. El README inicial explica la descarga del paquete
([Datos de noviembre](../../README.md#datos-de-noviembre-un-ejemplo-para-probar-el-panel))
y la preparación del entorno de logos ([Logos (opcional)](../../README.md#logos-opcional)):

```sh
# Desde la raíz del repositorio, en un entorno con scripts/logos/requirements.txt
# y rsvg-convert para las fuentes SVG.
.venv-logos/bin/python scripts/logos/descargar_catalogo.py \
  --paquete paquete-datos-2026-11 --buscar-faltantes \
  --reporte logos-descarga.json
```

Por cada marca del paquete, conserva el archivo si ya está en `assets/logos/`
y, si no, descarga la URL HTTP(S) del campo `fuente` de `data/brand_logos.yaml`
y la normaliza con `normalizar.py`. Una referencia `gs://` es un bucket
interno: no se intenta. Las filas con `pendiente` no tienen una fuente pública
verificada; las filas con `confianza: ninguna` no tienen logo a propósito.
`--hilos` fija las descargas en paralelo (6 por omisión, 12 como máximo).

Con `--buscar-faltantes`, para cada pendiente busca candidatos en los sitios
que nombra su fila del catálogo, en los de `seeds.py` y en los sitios oficiales
que declara el paquete (`comunes/oficiales.json`): el `logo` del JSON-LD, las
imágenes identificadas como logo (primero las del encabezado), los SVG en línea
y, como último recurso, los íconos que declara el sitio. Los candidatos quedan
en `logos-candidatos/` (o en `--candidatos`), nunca en `assets/logos/`. El
reporte distingue archivos existentes, descargados, normalizados, pendientes y
marcas sin logo, con la procedencia de cada descarga; al repetir, conserva la
procedencia de lo que se descargó antes.

Hay que mirar los candidatos: una web puede ofrecer un sello, un logo de otra
empresa o una fotografía. Uno aceptado se registra como `fuente` de su fila en
el catálogo (y se quita `pendiente`), y se vuelve a correr el comando. Uno
rechazado va a `decisiones/rechazados_reincorporacion.json`, con su URL y el
motivo, y no se vuelve a proponer ni a descargar. Después se regeneran los
fondos, conservando las medidas de los logos que no se descargaron:

```sh
.venv-logos/bin/python segunlaia/api/panel/tinta_de_logo.py \
  assets/logos --conservar-ausentes
```

Sin una imagen utilizable y confirmada se conserva el monograma: no es un
error de los datos de medición. Hay que contar con que, después de una
primera descarga, alrededor de una de cada cinco marcas siga con monograma:
algunas no tienen una fuente pública verificada en el catálogo, y otras
fallan al descargar porque el sitio bloquea las descargas automáticas o
cambió su logo de lugar. El reporte dice el motivo de cada una. Reiniciar el
panel después de agregar logos.

## Lo primero que hay que entender

**Este pipeline NO es capaz de decidir solo si un logo es correcto.** Comprueba que el
archivo venga del sitio de la marca, y eso no puede distinguir *«es su logo»* de *«es un
logo que está en su sitio»*. En la primera corrida, **46 de 362 logos que pasaron toda la
verificación automática estaban mal**: `abc` traía el de La Polar, `fintual` el de
TechCrunch, `isapre-colmena` una fotografía de un local de Salcobrand, `almagro` el de
Socovesa. En todos el dominio era correcto y el archivo venía del sitio de la marca.

Por eso el paso 8 —mirar los logos— **no es opcional ni es control de calidad: es parte
del algoritmo.** Los archivos de `decisiones/` son su salida, y sin ellos el pipeline
entrega logos equivocados. Si vas a extender esto, extiende también ese paso.

## Orden de ejecución

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
cd scripts/logos
../../.venv/bin/python probe.py        # 1. candidatos de dominio -> verificación HTTP
../../.venv/bin/python probe2.py $(cat "$LOGOS_TRABAJO/todo.txt")   # 2. reintento con curl
../../.venv/bin/python round3.py       # 3. candidatos corregidos + marca en el HTML crudo
../../.venv/bin/python wd.py           # 4. Wikidata: 2ª fuente de dominio (P856) + logos (P154)
../../.venv/bin/python consolidate.py  # 5. consolida señales -> state.json
../../.venv/bin/python harvest.py      # 6. baja y valida candidatos de imagen
../../.venv/bin/python pick.py         # 7. elige el mejor y normaliza a PNG 512x256
../../.venv/bin/python sheet.py        # 8. >>> PLIEGOS DE CONTACTO: MIRARLOS <<<
../../.venv/bin/python retry.py        # 9. reintenta lo rechazado en el paso 8
../../.venv/bin/python recover.py      #10. recupera faltantes (Wikidata + extracción amplia)
../../.venv/bin/python recover2.py     #11. 2ª recuperación (<svg> inline)
../../.venv/bin/python estimate.py     #12. estimaciones para lo que quedó sin nada
                                       #    -> volver al paso 8 con las estimaciones
../../.venv/bin/python assemble.py     #13. escribe el manifiesto y copia a assets/logos/
```

Los pasos 8 y 12 se retroalimentan: toda imagen nueva vuelve a pliego antes de entrar.

## El paso 8, en concreto

`sheet.py` compone los PNG en pliegos de 6×7 etiquetados con `brand_id` y nombre de la
marca, cada celda sobre fondo claro u oscuro según la luminancia del activo (si no, los
logos blancos sobre transparente se ven como celdas vacías). Se miran, y el veredicto se
escribe a mano en `decisiones/`:

- `rejected.json` — `brand_id` → por qué ese activo no es el logo de esa marca.
- `estimate_ok.json` — `brand_id` → `{confianza, nota}` para las estimaciones aceptadas.
- `estimate_rechazo.json` — estimaciones descartadas porque el activo es **de otra
  empresa**. No van a `estimada`: `estimada` significa «creemos que es este y no lo
  confirmamos», no «sabemos que no es».

Esos tres archivos están versionados junto al código a propósito: son trabajo humano
caro y no se regeneran solos.

## Correcciones a mano y subida al bucket

El bucket `mi-proyecto-recursos` (`logos/{brand_id}.png`) es lo que ve el
producto; el repositorio es la copia de trabajo. Una corrección suelta no pasa
por todo el pipeline:

1. Bajar el logo de la fuente más declarativa (SVG del encabezado del sitio
   oficial, luego Wikimedia Commons) y normalizarlo:
   `python normalizar.py <origen> ../../assets/logos/<brand_id>.png` (512x256,
   transparente, recortado con margen de 8 px; requiere Pillow y
   `rsvg-convert`).
2. Mirarlo sobre papel claro y oscuro, actualizar su fila en
   `data/brand_logos.yaml` y regenerar la tabla de papeles:
   `python segunlaia/api/panel/tinta_de_logo.py assets/logos`.

**Papel fijado.** Si la medida manda un logo al papel equivocado (el verde lima de
Falabella no alcanza el contraste mínimo y caía en oscuro), la fila del YAML lleva
`fondo: claro` (u `oscuro`). Al regenerar la tabla se copia a `fijados` en
`fondo_de_logo.json` y gana sobre la medida. Vale para el archivo del repositorio
y para el objeto del bucket idéntico a él; si después se sube un logo distinto, el
panel lo vuelve a medir.

`assemble.py` no conoce estas correcciones: si se vuelve a correr el pipeline
completo, las pisa. Un activo opaco (JPG con recuadro blanco) termina en papel
oscuro por la regla de `tinta_de_logo` y se ve como un marco negro: se
reemplaza por otro origen, no se recorta.

## Dónde escribe

- **Versionado:** `data/brand_logos.yaml`, `assets/logos/*.png`, y `decisiones/*.json`.
- **Intermedio:** `$LOGOS_TRABAJO` (por defecto `<repo>/.pytest_cache/logos-trabajo/`, que ya está en `.gitignore`): HTML crudo,
  imágenes sin normalizar, PNG normalizados, pliegos y los `.json` de estado.
  Se puede borrar; regenerarlo cuesta tiempo pero no dinero — el pipeline no llama a
  ningún servicio pagado.

`SEGUNLAIA_REPO` y `LOGOS_TRABAJO` permiten mover ambas cosas.

## Gotchas que costaron caro

- **Red:** `curl` tiene salida a internet, pero **solo fuera del sandbox**. Dentro, la
  resolución DNS falla para todo y parece que el host no existe.
- **Wikimedia exige User-Agent identificado.** Con UA de navegador devuelve `429`
  persistente, que parece rate-limit por ráfaga y manda a esperar en vez de a cambiar el
  encabezado. Con `Producto/versión (contacto)` responde `200`. Se perdió una vuelta
  entera en ese diagnóstico.
- **Wikidata devuelve homónimos con soltura.** P154 trajo el logo de *ALVIN* para `alvi`,
  el de *Nihon Falcom* para `falcom` y el de *Decathlon Francia 1976* para
  `decathlon-chile`. Hay que verificar la identidad del ítem, no solo que tenga logo.
- **Las páginas de bot-block contienen el propio dominio en su título**
  (`imperial.cl | 520: Web server is returning...`), así que "confirman" el dominio
  solas. `consolidate.py` tiene un filtro de interstitials por eso.
- **Los servicios de favicon de terceros devuelven el logo del representado**, no el del
  sitio: `kaufmann.cl` devolvió la estrella de Mercedes-Benz. Es la forma de fallar
  propia de esa fuente, y por eso todo lo que sale de ahí pasa por el paso 8.
- **`select.py` no es un nombre de archivo válido**: tapa el módulo `select` de la
  stdlib y rompe `subprocess`. Por eso `pick.py` se llama así.
