"""Una respuesta de Google AI Mode con su crudo de SerpApi, para la vista
que la dibuja como la ve el usuario en Google (`vista_ai_mode`).

Tiene la forma de filas de `beta-v1-20261119` (pregunta 1.1 de clínicas y
respuestas de otros rubros con tabla, enlaces dentro del texto y fórmulas),
con el texto inventado: los tokens de los redirectores de Google (`goto?url=…`) están
reemplazados por unos falsos y los extractos, acortados. La FORMA es la real:
`answer_text` es el `reconstructed_markdown` (con sus barras de escape, sus
marcadores `[n]` y los enlaces crudos de cada lugar) y `RAW` trae los mismos
bloques tipados, en el mismo orden.
"""
from __future__ import annotations

import json

GOTO = "https://www.google.com/goto?url=CAESfalso"
MAPS_1 = ("https://www.google.com/maps/dir//Av.+Manquehue+Nte.+1410,+Vitacura,"
          "+Regi%C3%B3n+Metropolitana/data=!4m6!4m5!1m1!4e2!1m2!1m1!1s0x9662ced5"
          "13235f8f:0xb555d18f0071c68c?entry=s&ved=1t:269504&ictx=111")
MAPS_2 = ("https://www.google.com/maps/dir//Av.+Recoleta+464,+8431661+Recoleta,"
          "+Regi%C3%B3n+Metropolitana/data=!4m6!4m5!1m1!4e2!1m2!1m1!1s0x9662c5be"
          "392e19a9:0x9971d897a27d16f5?entry=s&ved=1t:269504&ictx=111")


def _md_maps(url: str) -> str:
    """El enlace de Maps como lo escribe el markdown: con barras."""
    return url.replace("+", "\\+").replace("!", "\\!").replace("&ved=1t:269504", "")


ALEMANA = "Clínica Alemana de Santiago"
DAVILA = "Clínica Dávila"

ANSWER = (
    "En Chile, el sistema de salud privado cuenta con varias clínicas de alta "
    "demanda. De acuerdo con índices de prestigio como Merco Salud y "
    "plataformas como QuePlan.cl, las principales clínicas privadas del país se "
    "ordenan de esta forma breve: [0] [1] [2]\n\n"
    "### 1. Principales Clínicas en la Región Metropolitana\n\n"
    f"- {ALEMANA} — 3.8★ \\(1000 reviews\\) — Centro médico — Av. Manquehue Nte. "
    "1410 — Abierto — Una de las clínicas privadas más antiguas, "
    "tecnología y prestigio en el país. "
    f"\\({_md_maps(MAPS_1)}\\) \\({GOTO}1\\) [1] [3]\n"
    f"- {DAVILA} — 4.2★ \\(6200 reviews\\) — Hospital general — Av. Recoleta 464 "
    "— Cerrado — Una de las redes privadas con mayor número de camas "
    "\\(y urgencias\\) en Santiago. "
    f"\\({_md_maps(MAPS_2)}\\) \\({GOTO}2\\) [2]\n\n"
    "### 2. Costos de referencia\n\n"
    "| Clínica | Copago \\(Referencial \\+ IVA\\) |\n"
    "| --- | --- |\n"
    f"| {ALEMANA} | Desde \\~2,89% |\n"
    "| Clínica Santa María | Variable |\n\n"
    "Puedes revisar comparativas en [QuePlan](" + GOTO + "3) o el análisis de "
    "[Laudus](https://laudus.cl/contenidos/clinicas/) y consultar a la "
    "[Superintendencia de Salud](https://www.superdesalud.gob.cl/). Algunos "
    "planes cobran un $2\\% \\text{ a } 3\\%$ anual. [0]\n\n"
    "¿Quieres comparar [planes de salud](https://www.google.com/search?q=planes"
    "+de+salud&udm=50) según tu previsión?"
)

RAW = {
    "search_metadata": {"id": "falso", "status": "Success"},
    "search_parameters": {"engine": "google_ai_mode", "gl": "cl", "hl": "es"},
    "text_blocks": [
        {"type": "paragraph",
         "snippet": ("En Chile, el sistema de salud privado cuenta con varias "
                     "clínicas de alta demanda. De acuerdo con índices "
                     "de prestigio como Merco Salud y plataformas como "
                     "QuePlan.cl, las principales clínicas privadas del país se "
                     "ordenan de esta forma breve:"),
         "snippet_highlighted_words": [
             "las principales clínicas privadas del país se ordenan de esta "
             "forma breve:"],
         "reference_indexes": [0, 1, 2]},
        {"type": "heading",
         "snippet": "1. Principales Clínicas en la Región Metropolitana"},
        {"type": "list", "list": [
            {"local_result": {
                "title": ALEMANA, "data_cid": "0x9662ced513235f8f:0xb555d18f0071c68c",
                "thumbnail": "https://lh3.googleusercontent.com/falsa=s192",
                "rating": 3.8, "reviews": 1000, "type": "Centro médico",
                "address": "Av. Manquehue Nte. 1410", "open_state": "Abierto"},
             "snippet": ("Una de las clínicas privadas más antiguas, "
                         "tecnología y prestigio en el país."),
             "snippet_links": [
                 {"text": "Cómo llegar", "link": MAPS_1},
                 {"text": "Sitio web", "link": "https://www.clinicaalemana.cl/"}],
             "reference_indexes": [1, 3]},
            {"local_result": {
                "title": DAVILA, "data_cid": "0x9662c5be392e19a9:0x9971d897a27d16f5",
                "thumbnail": "https://lh3.googleusercontent.com/falsa2=s192",
                "rating": 4.2, "reviews": 6200, "type": "Hospital general",
                "address": "Av. Recoleta 464", "open_state": "Cerrado"},
             "snippet": ("Una de las redes privadas con mayor número de camas "
                         "(y urgencias) en Santiago."),
             "snippet_links": [
                 {"text": "Cómo llegar", "link": MAPS_2},
                 {"text": "Sitio web", "link": GOTO + "2"}],
             "reference_indexes": [2]},
        ]},
        {"type": "heading", "snippet": "2. Costos de referencia"},
        {"type": "table",
         "table": [["Clínica", "Copago (Referencial + IVA)"],
                   [ALEMANA, "Desde ~2,89%"],
                   ["Clínica Santa María", "Variable"]],
         "detailed": [[{"snippet": "Clínica"}, {"snippet": "Copago (Referencial + IVA)"}],
                      [{"snippet": ALEMANA}, {"snippet": "Desde ~2,89%"}],
                      [{"snippet": "Clínica Santa María"}, {"snippet": "Variable"}]]},
        {"type": "paragraph",
         "snippet": ("Puedes revisar comparativas en QuePlan o el análisis de "
                     "Laudus y consultar a la Superintendencia de Salud. Algunos "
                     "planes cobran un $2\\% \\text{ a } 3\\%$ anual."),
         "snippet_latex": ["2\\% \\text{ a } 3\\%"],
         "snippet_links": [
             {"text": "QuePlan", "link": GOTO + "3"},
             {"text": "Laudus", "link": "https://laudus.cl/contenidos/clinicas/"},
             {"text": "Superintendencia de Salud",
              "link": "https://www.superdesalud.gob.cl/"}],
         "reference_indexes": [0]},
        {"type": "paragraph",
         "snippet": "¿Quieres comparar planes de salud según tu previsión?",
         "snippet_links": [
             {"text": "planes de salud",
              "link": "https://www.google.com/search?q=planes+de+salud&udm=50"}]},
    ],
    "references": [
        {"index": 0, "title": "Clínicas de Chile: Inicio", "link": GOTO + "4",
         "snippet": "Clínicas de Chile A. G. es una asociación gremial.\\nReúne a 48 prestadores.",
         "source": "Clínicas de Chile",
         "source_icon": ("https://encrypted-tbn3.gstatic.com/faviconV2?url="
                         "https://www.clinicasdechile.cl&client=AIM&size=32")},
        {"index": 1, "title": "Ranking de clínicas con mejor reputación 2025",
         "link": "https://www.meganoticias.cl/nacional/ranking-clinicas.html",
         "snippet": "Merco Salud 2025: ranking reputacional sanitario.",
         "source": "Meganoticias",
         "source_icon": ("https://encrypted-tbn1.gstatic.com/faviconV2?url="
                         "https://www.meganoticias.cl&client=AIM&size=32"),
         "thumbnail": "https://encrypted-tbn1.gstatic.com/images?q=tbn:falsa"},
        {"index": 2, "title": "Todas las Clínicas y Hospitales de Chile",
         "link": GOTO + "5",
         "snippet": "QuePlan.cl lista 40 centros de salud en 16 regiones.",
         "source": "QuePlan.cl",
         "source_icon": ("https://encrypted-tbn2.gstatic.com/faviconV2?url="
                         "https://queplan.cl&client=AIM&size=32")},
        {"index": 3, "title": "Clínica Dávila Vespucio",
         "link": "https://www.google.com/maps/place/falso",
         "snippet": "Hospital general.", "source": "Google",
         "source_icon": ("https://encrypted-tbn0.gstatic.com/faviconV2?url="
                         "https://www.google.com&client=AIM&size=32")},
    ],
    "reconstructed_markdown": ANSWER,
}

#: Las fuentes de la vista `fuentes` (C12) para esta respuesta: la 3 (índice
#: 2) ya se resolvió; la 1 (índice 0) sigue pendiente.
FUENTES = [
    {"title": "Clínicas de Chile: Inicio", "position": 1, "url_final": None,
     "dominio_real": "clinicasdechile.cl", "estado_resolucion": "pendiente"},
    {"title": "Ranking de clínicas con mejor reputación 2025", "position": 2,
     "url_final": "https://www.meganoticias.cl/nacional/ranking-clinicas.html",
     "dominio_real": "meganoticias.cl", "estado_resolucion": "no_requeria"},
    {"title": "Todas las Clínicas y Hospitales de Chile", "position": 3,
     "url_final": "https://queplan.cl/blog/clinicas-de-chile",
     "dominio_real": "queplan.cl", "estado_resolucion": "resuelta"},
    {"title": "Clínica Dávila Vespucio", "position": 4,
     "url_final": "https://www.google.com/maps/place/falso",
     "dominio_real": "google.com", "estado_resolucion": "no_requeria"},
]


def pos(texto: str, n: int = 1) -> int:
    """`pos_char` (1-based) de la n-ésima aparición de `texto` en ANSWER."""
    i = -1
    for _ in range(n):
        i = ANSWER.index(texto, i + 1)
    return i + 1


def raw_json() -> str:
    """El crudo como lo guarda BigQuery: texto JSON."""
    return json.dumps(RAW, ensure_ascii=False)
