"""La espera por el arranque de Chrome (`tests/arranque_chrome.mjs`).

Todos los arneses de navegador esperan el puerto de depuración con esa
función. Se prueba con un «Chrome» falso (un script de node) para tener los
tres desenlaces que en CI no se pueden provocar a voluntad: Chrome tarda,
Chrome muere y Chrome no responde nunca. Lo que se afirma es lo que el error
le dice a quien lo lee: cuánto se esperó y en qué estado quedó el proceso.
"""
from __future__ import annotations

import json
import shutil
from tests.api.navegador import correr
import textwrap
from pathlib import Path

import pytest

MODULO = Path(__file__).parent / "arranque_chrome.mjs"
NODE = shutil.which("node")

pytestmark = pytest.mark.skipif(NODE is None, reason="falta node")

# Lanza `chrome_falso` con el perfil indicado y espera el puerto.
RUNNER = textwrap.dedent(
    """
    import { spawn } from "node:child_process";
    import { mkdtempSync } from "node:fs";
    import { tmpdir } from "node:os";
    import { join } from "node:path";
    import { esperarPuerto } from %(modulo)s;
    const perfil = mkdtempSync(join(tmpdir(), "falso-chrome-"));
    const proc = spawn(process.execPath, ["-e", process.argv[1], perfil],
      { stdio: ["ignore", "ignore", "pipe"] });
    const t0 = Date.now();
    try {
      const p = await esperarPuerto(perfil, proc, Number(process.argv[2]));
      console.log(JSON.stringify({ ok: p, ms: Date.now() - t0 }));
    } catch (e) {
      console.log(JSON.stringify({ error: e.message, ms: Date.now() - t0 }));
    }
    proc.kill("SIGKILL");
    """
) % {"modulo": json.dumps(MODULO.as_uri())}

PUBLICA = (
    "const fs=require('fs'),p=require('path');"
    "setTimeout(()=>fs.writeFileSync(p.join(process.argv[1],'DevToolsActivePort'),"
    "'4242\\n/devtools/browser/x'),%d);setTimeout(()=>{},30000)"
)


def _mirar(chrome_falso: str, espera_ms: int) -> dict:
    r = correr(
        [NODE, "--input-type=module", "-e", RUNNER, chrome_falso, str(espera_ms)],
        capture_output=True, text=True, timeout=60,
    )
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout.strip().splitlines()[-1])


def test_un_chrome_lento_se_espera_y_devuelve_su_puerto():
    # Tarda 1,5 s: más que cualquier espera corta, menos que el tope.
    v = _mirar(PUBLICA % 1500, 20000)
    assert v.get("ok") == "4242", v
    assert v["ms"] >= 1400, "volvió antes de que Chrome publicara: no esperó"


def test_un_chrome_que_muere_falla_enseguida_con_su_codigo_y_su_stderr():
    v = _mirar("console.error('no hay display'); process.exit(3)", 20000)
    assert "código de salida 3" in v["error"], v
    assert "no hay display" in v["error"], v
    assert v["ms"] < 5000, "esperó el tope entero a un proceso que ya había muerto"


def test_un_chrome_que_no_responde_dice_cuanto_espero_y_que_seguia_vivo():
    v = _mirar("setTimeout(()=>{},30000)", 600)
    assert "tras " in v["error"] and "tope 600 ms" in v["error"], v
    assert "seguía vivo" in v["error"], v
    assert v["ms"] >= 600
