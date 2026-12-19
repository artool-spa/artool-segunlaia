# Fixtures de los tests

La suite corre solo contra estos archivos: **nunca llama a un proveedor de IA,
a Apify, a SerpApi ni a un servicio pago**.

## Respuestas de ejemplo escritas a mano

Los proveedores no permiten redistribuir sus respuestas. Por eso las
respuestas que leen los tests son ejemplos escritos a mano:

- **`<caso>.ejemplo.json`**: texto corto en español, con la forma exacta del
  payload del proveedor (campos, citas, URLs, uso de tokens) que el test
  necesita. Su clave `_nota` lo dice: «Respuesta de ejemplo escrita a mano
  para los tests; no es una respuesta de una IA.». Las marcas reales
  aparecen solo en listados neutros, sin cifras, rankings ni críticas. Los
  lectores de los tests descartan las claves que empiezan con `_` antes de
  usar el payload.
- **`<caso>.synthetic.json`**: casos armados a mano que ningún proveedor
  devolvió en una captura (errores, respuestas vacías, rechazos), con
  `"_synthetic": true`.
- **`paquete_muestra/`**: un paquete de datos con marcas ficticias.

## Reglas

1. Un test nuevo usa un `.ejemplo.json` o un `.synthetic.json`.
2. Si un campo llega vacío en el proveedor (`sources: []`,
   `queryFanOut: []`), el ejemplo lo conserva vacío: es un caso que el código
   debe manejar.
3. Un ejemplo es corto y no se arma pegando una respuesta real.

## Layout

```
tests/fixtures/
  api/<proveedor>/          # respuestas de la API de cada proveedor (método `api`)
  api/google_ai_mode/       # Google AI Mode por SerpApi (método `api`)
  apify/<actor>/            # un ítem del dataset de cada actor de Apify (método `scraped`)
  raw_responses/            # filas normalizadas de `raw_responses` (ver su README)
  scoring/                  # filas para el matcher y el puntaje
  cualitativa/              # respuestas y totales para el extractor cualitativo
  paquete_muestra/          # paquete de datos de ejemplo (marcas ficticias)
```
