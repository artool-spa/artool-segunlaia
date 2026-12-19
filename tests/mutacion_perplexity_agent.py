"""Arnés de mutación del provider de Perplexity (Agent API).

Aplica cada mutante sobre `segunlaia/providers/api_providers.py`, corre
`TestPerplexityApiProvider` y restaura el archivo. Un mutante cuyo texto no
aparece exactamente una vez NO se cuenta como sobreviviente: se reporta
«no aplicado» y el arnés sale con error.

Uso: python tests/mutacion_perplexity_agent.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
OBJETIVO = RAIZ / "segunlaia" / "providers" / "api_providers.py"
PRUEBA = "tests/test_api_providers.py::TestPerplexityApiProvider"

MUTANTES = {
    "P1 sin guardia de modelo": ("        if respondio != self.model:\n",
                                 "        if False:\n"),
    "P2 sin user_location": ('            tool["user_location"] = {"country": "CL"}\n',
                             "            pass\n"),
    "P3 endpoint viejo": ('BASE_URL = "https://api.perplexity.ai/v1/agent"',
                          'BASE_URL = "https://api.perplexity.ai/chat/completions"'),
    "P4 modelo por omisión sonar-pro": ('    "perplexity": "perplexity/sonar",\n',
                                        '    "perplexity": "sonar-pro",\n'),
    "P5 sin fuentes": ('            if item.get("type") == "search_results":\n',
                       '            if item.get("type") == "search_results_x":\n'),
    "P6 status incompleto pasa": ('        if data.get("status") not in (None, "completed") and status != "error":\n',
                                  '        if False:\n'),
    "P7 temperature siempre": ("        if self.temperature is not None:\n            payload",
                               "        if True:\n            payload"),
    "P8 platform_detail = pedido": ('            platform_detail=respondio or "",\n',
                                    '            platform_detail=self.model,\n'),
}


def main() -> int:
    original = OBJETIVO.read_text()
    vivos, no_aplicados = [], []
    try:
        for nombre, (viejo, nuevo) in MUTANTES.items():
            if original.count(viejo) != 1:
                no_aplicados.append(nombre)
                print(f"NO APLICADO  {nombre} (aparece {original.count(viejo)} veces)")
                continue
            OBJETIVO.write_text(original.replace(viejo, nuevo))
            r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p",
                                "no:cacheprovider", PRUEBA], cwd=RAIZ,
                               capture_output=True, text=True)
            muerto = r.returncode != 0
            print(f"{'muerto' if muerto else 'VIVO  '}  {nombre}")
            if not muerto:
                vivos.append(nombre)
    finally:
        OBJETIVO.write_text(original)
    print(f"{len(MUTANTES) - len(vivos) - len(no_aplicados)}/{len(MUTANTES)} muertos")
    return 1 if vivos or no_aplicados else 0


if __name__ == "__main__":
    sys.exit(main())
