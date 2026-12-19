"""Arnés de mutación del costo real y el tope de gasto (captura v2).

Cada mutante reemplaza un texto que debe aparecer EXACTAMENTE una vez en su
archivo; si no aparece así, se reporta «no aplicado» y el arnés falla (un
mutante no aplicado no es un sobreviviente). Restaura siempre el archivo.

Uso: python tests/mutacion_costo_real.py
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
COSTO = "segunlaia/costo_real.py"
JOB = "segunlaia/alpha_job.py"
CK = "segunlaia/alpha_checkpoint.py"
PROV = "segunlaia/providers/api_providers.py"
APIFY = "segunlaia/providers/apify_provider.py"
PRUEBAS = ["tests/test_costo_real.py",
           "tests/test_costo_real_apify.py",
           "tests/test_apify_costo_runs_fallidos.py",
           "tests/test_apify_copilot_reintento.py",
           "tests/test_alpha_job_costo_apify.py",
           "tests/test_alpha_job.py::TestTopeDeGastoPorCostoReal",
           "tests/test_alpha_job.py::TestGastoPrevioReal",
           "tests/test_api_providers.py::TestAnthropicApiProvider"]

MUTANTES = [
    ("C1 cache de OpenAI a tarifa completa", COSTO,
     "cache * (t.entrada_cache or t.entrada)", "cache * t.entrada"),
    ("C2 sin búsquedas de OpenAI", COSTO,
     '+ salida * t.salida) / 1e6 + busquedas * USD_POR_BUSQUEDA["chatgpt"]',
     "+ salida * t.salida) / 1e6"),
    ("C10 Chat Completions leído como Responses", COSTO,
     '    if "prompt_tokens" in u:\n', "    if False:\n"),
    ("C3 Claude sin vueltas de pause_turn", COSTO,
     "usos = [raw[\"usage\"], *(raw.get(CLAVE_USOS_PAUSE_TURN) or [])]",
     "usos = [raw[\"usage\"]]"),
    ("C4 Gemini sin razonamiento", COSTO,
     'salida = _n(u.get("candidates_token_count")) + _n(u.get("thoughts_token_count"))',
     'salida = _n(u.get("candidates_token_count"))'),
    ("C5 Gemini sin grounding", COSTO,
     "/ 1e6 + consultas * USD_POR_BUSQUEDA[\"gemini\"]", "/ 1e6"),
    ("C6 vigencia ignorada", COSTO,
     "if modelo.startswith(p) and d <= fecha[:10]]", "if modelo.startswith(p)]"),
    ("C7 fila sin precio cuesta cero", COSTO,
     '    if costo is None:\n        return costo_por_llamada(platform, method), "tabla"',
     '    if costo is None:\n        return 0.0, "tabla"'),
    ("C8 error sin raw usa tabla", COSTO,
     '            return 0.0, "sin_respuesta"', '            return costo_por_llamada(platform, method), "sin_respuesta"'),
    ("C9 serpapi gratis", COSTO,
     "USD_POR_LLAMADA_SERPAPI = 0.010", "USD_POR_LLAMADA_SERPAPI = 0.0"),
    ("J1 el trozo suma la estimación", JOB,
     "cruzo_umbral = gasto.registrar_usd(costo_trozo)",
     "cruzo_umbral = gasto.registrar(*superficie, len(trozo))"),
    ("J2 el tope nunca se marca", JOB,
     "            if tope_usd is not None and gasto.total_usd >= tope_usd:\n                tope_alcanzado.set()",
     "            if False:\n                tope_alcanzado.set()"),
    ("J3 sin gasto previo al relanzar", JOB,
     "        gasto.total_usd = previo\n", "        gasto.total_usd = 0.0\n"),
    ("J4 tope por omisión apagado", JOB,
     "    if not crudo:\n        return TOPE_GASTO_DEFAULT_USD", "    if not crudo:\n        return None"),
    ("J5 tope inválido se acepta", JOB,
     "    if valor <= 0:\n        raise SystemExit(", "    if False:\n        raise SystemExit("),
    ("J6 los trozos no miran el tope", JOB,
     "            if tope_alcanzado.is_set():\n                log.warning(",
     "            if False:\n                log.warning("),
    ("J7 el cierre no avisa del tope", JOB,
     "    if tope_alcanzado.is_set():\n        print(", "    if False:\n        print("),
    ("J8 no aborta si el previo ya llegó al tope", JOB,
     "    if tope_usd is not None and gasto.total_usd >= tope_usd:\n        raise TopeDeGastoAlcanzado(",
     "    if False:\n        raise TopeDeGastoAlcanzado("),
    ("K1 registrar_usd no suma", CK,
     "        with self._lock:\n            self.total_usd += costo\n",
     "        with self._lock:\n            self.total_usd += 0\n"),
    ("P1 provider no guarda pause_turn", PROV,
     '            usos_previos.append(response.usage.model_dump(mode="json"))\n', ""),
    # Runs de Apify no exitosos y costo arrastrado al reemplazar filas 'error'.
    ("A1 run fallido sin costo", APIFY,
     "costo_usd=self._costo_de_run_fallido(run) if run is not None else 0.0,",
     "costo_usd=0.0,"),
    ("A2 los intentos fallidos no se acumulan", APIFY,
     'pagado_en_fallidos += getattr(exc, "costo_usd", 0.0)', "pagado_en_fallidos += 0.0"),
    ("A3 el intento exitoso no recibe lo fallido", APIFY,
     "            repartir_costo(outcomes, pagado_en_fallidos)\n            return outcomes",
     "            return outcomes"),
    ("A4 el lote agotado no recibe lo fallido", APIFY,
     "        repartir_costo(outcomes, pagado_en_fallidos)\n        return outcomes\n",
     "        return outcomes\n"),
    ("A5 los ítems del run fallido no fijan piso", APIFY,
     "return costo_run_usd(run, n_items) or 0.0", "return costo_run_usd(run, 0) or 0.0"),
    ("A6 repartir pisa el costo anotado", APIFY,
     "anotar_costo(outcome, costo_de_outcome(outcome) + parte)", "anotar_costo(outcome, parte)"),
    ("R1 el arrastre no se suma", COSTO,
     "    return usd + arrastrado, fuente", "    return usd, fuente"),
    ("R2 la clave del arrastre queda en el raw_item", COSTO,
     "    resto = {k: v for k, v in raw.items() if k != CLAVE_COSTO_PREVIO_USD}\n",
     "    resto = raw\n"),
    ("R3 arrastre inválido se acepta", COSTO,
     "        valor = 0.0\n", "        pass\n"),
    ("J9 la fila nueva no arrastra", JOB,
     "arrastrado = arrastrar_costo_previo(filas, costo_previo_errores)", "arrastrado = 0.0"),
    ("J10 lo arrastrado se cuenta dos veces", JOB,
     "            costo_trozo -= arrastrado\n", "            costo_trozo -= 0\n"),
    ("J11 no se leen los costos de las filas error", JOB,
     "            if replace_error_rows else {})", "            if False else {})"),
    ("J12 la consulta trae todas las filas", JOB,
     "WHERE run_id = @run_id AND status = 'error'", "WHERE run_id = @run_id"),
    ("J13 el mapa incluye filas sin costo", JOB,
     "    return {rid: usd for rid, usd in costos.items() if usd > 0}", "    return costos"),
    ("J14 el arrastre no se consume", JOB,
     'usd = previos.pop(fila["response_id"], 0.0)', 'usd = previos.get(fila["response_id"], 0.0)'),
]


def main() -> int:
    vivos, no_aplicados = [], []
    for nombre, ruta, viejo, nuevo in MUTANTES:
        archivo = RAIZ / ruta
        original = archivo.read_text()
        if original.count(viejo) != 1:
            no_aplicados.append(nombre)
            print(f"NO APLICADO  {nombre} (aparece {original.count(viejo)} veces)")
            continue
        try:
            archivo.write_text(original.replace(viejo, nuevo))
            r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "-p",
                                "no:cacheprovider", *PRUEBAS], cwd=RAIZ,
                               capture_output=True, text=True)
        finally:
            archivo.write_text(original)
        muerto = r.returncode != 0
        print(f"{'muerto' if muerto else 'VIVO  '}  {nombre}", flush=True)
        if not muerto:
            vivos.append(nombre)
    print(f"{len(MUTANTES) - len(vivos) - len(no_aplicados)}/{len(MUTANTES)} muertos")
    return 1 if vivos or no_aplicados else 0


if __name__ == "__main__":
    sys.exit(main())
