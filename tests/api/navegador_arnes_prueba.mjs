/* Arnés mínimo para probar el cierre del navegador (`test_navegador_se_cierra.py`).
 *
 * Lanza Chrome como los arneses de verdad, espera a que esté arriba, avisa
 * por stdout (LISTO <pid>) y se queda dormido a mitad de camino.
 *
 *   node navegador_arnes_prueba.mjs <chrome> [antiguo]
 *
 * `antiguo` lanza con el patrón de antes (spawn directo, sin el helper) para
 * demostrar el hueco que cierra `tests/api/navegador.py`.
 */
import { spawn } from "node:child_process";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../navegador.mjs";

const chrome = process.argv[2];
const antiguo = process.argv[3] === "antiguo";
const perfil = antiguo
  ? mkdtempSync(join(tmpdir(), `segunlaia-chrome-${process.env.SEGUNLAIA_NAV_SESION || "manual"}-antiguo-`))
  : perfilTemporal("prueba");
const args = ["--headless=new", "--disable-gpu", "--no-sandbox", "--remote-debugging-port=0",
  `--user-data-dir=${perfil}`, "--no-first-run", "about:blank"];
const proc = (antiguo ? spawn : lanzarChrome)(chrome, args, { stdio: ["ignore", "ignore", "pipe"] });
await esperarPuerto(perfil, proc);
console.log(`LISTO ${proc.pid}`);
await new Promise((r) => setTimeout(r, 120000));
