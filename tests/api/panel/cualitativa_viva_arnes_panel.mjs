/* Abre la ficha de una marca contra el DATO VIVO y mira que la zona
 * cualitativa se pinte: las secciones públicas, sus citas y el modal.
 *
 *   node cualitativa_viva_arnes_panel.mjs <url> <chrome> <marca>
 */
import { mkdtempSync, readFileSync, rmSync, existsSync, mkdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const [url, chrome, marca] = process.argv.slice(2, 5);

const perfil = perfilTemporal("cuali-viva");
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=1280,900", "--remote-debugging-port=0",
  `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
  "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] }); // stderr: lo lee esperarPuerto

const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

const puerto = () => esperarPuerto(perfil, proc);

async function main() {
  const p = await puerto();
  const info = await (await fetch(`http://127.0.0.1:${p}/json/list`)).json();
  const blanco = info.find((t) => t.type === "page");
  const ws = new WebSocket(blanco.webSocketDebuggerUrl);
  await new Promise((ok, mal) => { ws.onopen = ok; ws.onerror = mal; });

  let n = 0;
  const pend = new Map();
  let cargada = false;
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pend.has(msg.id)) { pend.get(msg.id)(msg); pend.delete(msg.id); }
    else if (msg.method === "Page.loadEventFired") cargada = true;
  };
  const cdp = (method, params = {}) => new Promise((ok) => {
    const id = ++n; pend.set(id, ok);
    ws.send(JSON.stringify({ id, method, params }));
  });
  const evaluar = async (expr) => {
    const r = await cdp("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.result?.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails));
    return r.result.result.value;
  };

  await cdp("Page.enable");
  await cdp("Runtime.enable");

  await cdp("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });
  await cdp("Page.navigate", { url: `${url}#/marca/${marca}` });
  for (let i = 0; i < 200 && !cargada; i++) await dormir(50);
  /* El dato vivo tarda: la ficha y su zona cualitativa llegan por separado. */
  for (let i = 0; i < 600; i++) {
    if (await evaluar(`!!document.querySelector("#vista .ficha .cita-btn")`)) break;
    await dormir(100);
  }
  const salida = await evaluar(`(() => {
    const f = document.querySelector("#vista .ficha");
    return {
      hayFicha: !!f,
      secciones: f ? [...f.querySelectorAll("h2")].map((h) => h.textContent) : [],
      citas: f ? f.querySelectorAll(".cita-btn").length : 0,
      textosDeCita: f ? [...f.querySelectorAll(".cita-btn .cita")].slice(0, 5).map((c) => c.textContent) : [],
      pestanas: f ? [...f.querySelectorAll("[role=tab]")].map((b) => b.textContent) : [],
      texto: f ? f.textContent.slice(0, 4000) : "",
    };
  })()`);
  if (salida.citas) {
    await evaluar(`document.querySelector("#vista .ficha .cita-btn").click()`);
    for (let i = 0; i < 100; i++) {
      if (await evaluar(`!!document.querySelector("#resp-cuerpo .texto-llm")`)) break;
      await dormir(100);
    }
    salida.modal = await evaluar(`(() => ({ abierto: document.getElementById("respuesta-completa").open,
      titulo: document.getElementById("resp-tit").textContent,
      cuerpo: document.getElementById("resp-cuerpo").textContent.slice(0, 120) }))()`);
  }
  process.stdout.write(JSON.stringify(salida));
  ws.close();
}

async function limpiar() {
  proc.kill("SIGKILL");
  await new Promise((ok) => (proc.exitCode === null ? proc.once("exit", ok) : ok()));
  for (let i = 0; i < 20; i++) {
    try { rmSync(perfil, { recursive: true, force: true }); return; }
    catch { await dormir(100); }
  }
}

let falla = null;
try { await main(); } catch (e) { falla = e; }
await limpiar();
if (falla) { console.error(falla?.stack || String(falla)); process.exit(1); }
