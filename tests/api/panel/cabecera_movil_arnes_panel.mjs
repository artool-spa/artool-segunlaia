/* Mira la CABECERA del panel en un teléfono: ¿alguna pieza queda encima de
 * otra? Lo hace en la pantalla de ingreso (sin sesión), que es donde se vio
 * el defecto, y con sesión.
 *
 * Chrome headless por CDP, sin paquetes de npm. Imprime JSON por stdout:
 * { "<ancho>": { ingreso: {...}, sesion: {...} } }; quien asevera es pytest.
 *
 *   node cabecera_movil_arnes_panel.mjs <url-sin-auth> <url-con-auth-local> <chrome> <ancho>...
 */
import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const [urlIngreso, urlSesion, chrome, ...anchos] = process.argv.slice(2);
const perfil = perfilTemporal("cabecera-movil");
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=1280,900", "--remote-debugging-port=0", `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
  "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] });
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

/* Las piezas con caja propia de la cabecera. El logo se compara por sus hijos
 * (punto, nombre, «×», marca) y no por el contenedor, que las contiene. */
const MIDE = `(() => {
  const cab = document.querySelector(".cabecera");
  const SEL = ".sia-punto,.sia-nombre,.sia-por,.sia-empresa,.sia-menu-btn,.tema,.btn-salir," +
              ".sia-web-empresa,.sia-metodologia,.sia-historia,.sia-sep,.sia-volver,.migas";
  const cajas = [];
  for (const e of cab.querySelectorAll(SEL)) {
    const cs = getComputedStyle(e), r = e.getBoundingClientRect();
    if (cs.display === "none" || cs.visibility === "hidden" || r.width < 2 || r.height < 2 || e.closest("[hidden]")) continue;
    cajas.push({ n: String(e.className.baseVal ?? e.className).split(" ")[0], x1: r.left, y1: r.top, x2: r.right, y2: r.bottom });
  }
  const choques = [];
  for (let i = 0; i < cajas.length; i++) for (let j = i + 1; j < cajas.length; j++) {
    const a = cajas[i], b = cajas[j];
    const ox = Math.min(a.x2, b.x2) - Math.max(a.x1, b.x1), oy = Math.min(a.y2, b.y2) - Math.max(a.y1, b.y1);
    if (ox > 1 && oy > 1) choques.push(a.n + " x " + b.n);
  }
  return { choques, piezas: cajas.map((c) => c.n), fuera: cajas.filter((c) => c.x2 > innerWidth + 1 || c.x1 < -1).map((c) => c.n),
           desborde: document.documentElement.scrollWidth > innerWidth };
})()`;

async function main() {
  const p = await esperarPuerto(perfil, proc);
  const info = await (await fetch(`http://127.0.0.1:${p}/json/list`)).json();
  const ws = new WebSocket(info.find((t) => t.type === "page").webSocketDebuggerUrl);
  await new Promise((ok, mal) => { ws.onopen = ok; ws.onerror = mal; });
  let n = 0; const pend = new Map(); let cargas = 0;
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pend.has(msg.id)) { pend.get(msg.id)(msg); pend.delete(msg.id); }
    else if (msg.method === "Page.loadEventFired") cargas++;
  };
  const cdp = (method, params = {}) => new Promise((ok) => { const id = ++n; pend.set(id, ok); ws.send(JSON.stringify({ id, method, params })); });
  const evaluar = async (expr) => {
    const r = await cdp("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.result?.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails));
    return r.result.result.value;
  };
  await cdp("Page.enable"); await cdp("Runtime.enable");
  const salida = {};
  for (const w of anchos) {
    salida[w] = {};
    await cdp("Emulation.setDeviceMetricsOverride", { width: Number(w), height: 800, deviceScaleFactor: 2, mobile: true });
    for (const [estado, url] of [["ingreso", urlIngreso], ["sesion", urlSesion]]) {
      const antes = cargas;
      await cdp("Page.navigate", { url });
      for (let i = 0; i < 200 && cargas === antes; i++) await dormir(50);
      /* `app.js` arranca con un `await fetch`: se espera a que la pantalla se resuelva. */
      for (let i = 0; i < 100; i++) {
        const listo = await evaluar(`!document.getElementById("vista").querySelector(".cargando") || !document.getElementById("login").hidden`);
        if (listo) break;
        await dormir(100);
      }
      await dormir(300);
      salida[w][estado] = await evaluar(MIDE);
    }
  }
  process.stdout.write(JSON.stringify(salida));
  ws.close();
}

async function limpiar() {
  proc.kill("SIGKILL");
  await new Promise((ok) => (proc.exitCode === null ? proc.once("exit", ok) : ok()));
  for (let i = 0; i < 20; i++) { try { rmSync(perfil, { recursive: true, force: true }); return; } catch { await dormir(100); } }
}
let falla = null;
try { await main(); } catch (e) { falla = e; }
await limpiar();
if (falla) { console.error(falla?.stack || String(falla)); process.exit(1); }
