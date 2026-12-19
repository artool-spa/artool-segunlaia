# Ejemplos de filas `raw_responses`

Filas de ejemplo de la tabla `raw_responses`, con la forma exacta que leen
los lectores del pipeline. El esquema vive en
`infra/esquemas/raw_responses.json`.

- `scraped_chatgpt_ok.ejemplo.json` — camino feliz; `sources` normalizado
  (title/url/domain/position), `query_fan_out` vacío.
- `scraped_google_ai_mode_sources_vacias.ejemplo.json` — `sources: []` con
  `status='ok'`: una respuesta sin fuentes no es una falla.
- `scraped_error.synthetic.json` — `status='error'` con `error_message`,
  armado a mano (`"_synthetic": true`).

Los `.ejemplo.json` son respuestas de ejemplo escritas a mano, no
respuestas de una IA: lo dice su clave `_nota`, que los tests descartan antes
de usar la fila. `response_id` es el sha256 calculado según la regla de
`segunlaia/models.py` (`response_id`): sirve como vector de prueba del hash.
