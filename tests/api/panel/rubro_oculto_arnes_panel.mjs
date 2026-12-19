/* El desglose de un rubro que la lista no muestra, MIRADO en Chrome.
 *
 *   node rubro_oculto_arnes_panel.mjs <url-del-panel> <chrome> <#/categoria/a,#/categoria/b> [--capturas <dir>]
 *
 * Devuelve por stdout un JSON { <hash>: { nuevo, titulo, columnas, texto }, errores }.
 * Quien asevera es `test_rubro_oculto_vista_nueva.py`.
 */
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const [url, chrome, lista] = process.argv.slice(2, 5);
const hashes = lista.split(",");
const iCap = process.argv.indexOf("--capturas");
const dirCapturas = iCap > 0 ? process.argv[iCap + 1] : null;

const perfil = perfilTemporal("rubro-oculto");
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
  for (const h of hashes) {
    await cdp("Page.navigate", { url: "about:blank" });
    await dormir(100);
    await cdp("Page.navigate", { url: `${url}${h}` });
    await esperar("document.querySelector('#vista .cg-desglose, #vista .vacio, #vista .error') || (document.querySelector('#vista') && document.querySelector('#vista').innerText.length > 200 && !document.querySelector('#vista .cargando'))");
    await dormir(900);
    salida[h] = await evaluar(`({
      nuevo: !!document.querySelector("#vista .cg-desglose"),
      titulo: (document.querySelector("#vista .cg-des-titulo") || {}).textContent || null,
      columnas: [...document.querySelectorAll("#vista .cg-rk")].map((c) => ({
        titulo: c.querySelector(".cg-rk-titulo").textContent,
        filas: c.querySelectorAll(".cg-rk-fila").length,
        valores: [...c.querySelectorAll(".cg-rk-val")].map((v) => v.textContent) })),
      texto: document.querySelector("#vista").innerText,
    })`);
    if (dirCapturas) {
      for (let i = 0; i < 40 && await evaluar(`!!document.querySelector("#precarga.on")`); i++) await dormir(100);
      await dormir(400);
      const alto = await evaluar("document.documentElement.scrollHeight");
      const s = await cdp("Page.captureScreenshot", { format: "png", captureBeyondViewport: true,
        clip: { x: 0, y: 0, width: 1280, height: Math.min(alto, 4000), scale: 1 } });
      writeFileSync(join(dirCapturas, `${h.replace(/[^a-z0-9-]+/gi, "_")}.png`), Buffer.from(s.result.data, "base64"));
    }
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
