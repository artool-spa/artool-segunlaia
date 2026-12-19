/* `/rubro/<id>` (la dirección que se comparte) abierta en Chrome.
 *
 *   node og_rubro_arnes_panel.mjs <origen> <chrome> </rubro/a,/rubro/b#/marca/x>
 *
 * Devuelve por stdout un JSON { <ruta>: { desglose, titulo, direccion, ogUrl, texto }, errores }.
 * Quien asevera es `test_og_por_rubro_navegador.py`.
 */
import { rmSync } from "node:fs";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const [origen, chrome, lista] = process.argv.slice(2, 5);
const rutas = lista.split(",");

const perfil = perfilTemporal("og-rubro");
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=1280,900", "--remote-debugging-port=0", `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] });
/* Chrome no sobrevive al arnés: ni por un fallo ni por una interrupción. */
for (const sig of ["SIGINT", "SIGTERM"]) process.on(sig, () => { proc.kill("SIGKILL"); process.exit(1); });
process.on("exit", () => { try { proc.kill("SIGKILL"); } catch { /* ya terminó */ } });
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

async function main() {
  const p = await esperarPuerto(perfil, proc);
  const pags = await (await fetch(`http://127.0.0.1:${p}/json`)).json();
  const ws = new WebSocket(pags.find((x) => x.type === "page").webSocketDebuggerUrl);
  await new Promise((r, e) => { ws.addEventListener("open", r); ws.addEventListener("error", e); });
  let n = 0;
  const pend = new Map();
  const errores = [];
  ws.addEventListener("message", (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); }
    if (m.method === "Runtime.exceptionThrown") errores.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
    if (m.method === "Runtime.consoleAPICalled" && m.params.type === "error") errores.push("console.error: " + m.params.args.map((a) => a.value ?? a.description).join(" "));
  });
  const cdp = (method, params = {}) => new Promise((ok) => { const id = ++n; pend.set(id, ok); ws.send(JSON.stringify({ id, method, params })); });
  const evaluar = async (expr) => {
    const r = await cdp("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.result?.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails).slice(0, 2000));
    return r.result.result.value;
  };
  const esperar = async (expr, ms = 20000) => {
    const fin = Date.now() + ms;
    while (Date.now() < fin) { if (await evaluar(`!!(${expr})`)) return true; await dormir(80); }
    return false;
  };
  await cdp("Page.enable");
  await cdp("Runtime.enable");
  await cdp("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });
  const salida = {};
  for (const r of rutas) {
    await cdp("Page.navigate", { url: "about:blank" });
    await dormir(100);
    await cdp("Page.navigate", { url: `${origen}${r}` });
    await esperar("document.querySelector('#vista .cg-desglose, #vista .f-ficha, #vista .vacio, #vista .error') || (document.querySelector('#vista') && document.querySelector('#vista').innerText.length > 200 && !document.querySelector('#vista .cargando'))");
    await dormir(900);
    salida[r] = await evaluar(`({
      desglose: !!document.querySelector("#vista .cg-desglose"),
      titulo: (document.querySelector("#vista .cg-des-titulo") || {}).textContent || null,
      direccion: location.pathname + location.hash,
      ogUrl: (document.querySelector('meta[property="og:url"]') || {}).content || null,
      texto: document.querySelector("#vista").innerText.slice(0, 600),
    })`);
  }
  salida.errores = errores;
  process.stdout.write(JSON.stringify(salida));
  ws.close();
}

main().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exitCode = 1; })
  .finally(() => {
    proc.kill("SIGKILL");
    setTimeout(() => { try { rmSync(perfil, { recursive: true, force: true }); } catch { /* sin limpiar */ } }, 300);
  });
