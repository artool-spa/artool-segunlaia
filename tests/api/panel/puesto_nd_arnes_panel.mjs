/* El puesto «ND» de las marcas sin menciones en la vista de rubro, MIRADO en Chrome.
 *
 * Chrome headless por CDP. Abre #/categoria/banca y devuelve por stdout, por
 * columna, qué hay en la celda del puesto de cada fila. Quien asevera es
 * `test_puesto_nd_navegador.py`.
 *
 *   node puesto_nd_arnes_panel.mjs <url-del-panel> <chrome> [--capturas <dir> --prefijo <txt>]
 */
import { rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const [url, chrome] = process.argv.slice(2, 4);
const arg = (k) => { const i = process.argv.indexOf(k); return i > 0 ? process.argv[i + 1] : null; };
const dirCapturas = arg("--capturas");
const prefijo = arg("--prefijo") || "rubro";

const perfil = perfilTemporal("puesto-nd");
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=1280,900", "--remote-debugging-port=0", `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] });
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

async function main() {
  const p = await esperarPuerto(perfil, proc);
  const lista = await (await fetch(`http://127.0.0.1:${p}/json`)).json();
  const ws = new WebSocket(lista.find((x) => x.type === "page").webSocketDebuggerUrl);
  await new Promise((r, e) => { ws.addEventListener("open", r); ws.addEventListener("error", e); });
  let n = 0;
  const pend = new Map();
  ws.addEventListener("message", (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); }
  });
  const cdp = (method, params = {}) => new Promise((ok) => { const id = ++n; pend.set(id, ok); ws.send(JSON.stringify({ id, method, params })); });
  const evaluar = async (expr) => {
    const r = await cdp("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.result?.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails).slice(0, 2000));
    return r.result.result.value;
  };
  const esperar = async (expr, ms = 40000) => {
    const fin = Date.now() + ms;
    while (Date.now() < fin) { if (await evaluar(`!!(${expr})`)) return true; await dormir(80); }
    return false;
  };
  await cdp("Page.enable");
  await cdp("Runtime.enable");
  await cdp("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });
  await cdp("Page.navigate", { url: `${url}#/categoria/banca` });
  if (!await esperar("document.querySelector('#vista .cg-desglose .cg-rk-fila')")) throw new Error("no llegó la vista de rubro");
  await dormir(600);
  for (let i = 0; i < 40 && await evaluar(`!!document.querySelector("#precarga.on")`); i++) await dormir(100);
  await dormir(400);
  if (dirCapturas) {
    const caja = await evaluar(`(() => { const r = document.querySelector("#vista .cg-rankings").getBoundingClientRect();
      return { y: Math.max(0, r.top + window.scrollY - 20), h: r.height + 40 }; })()`);
    const s = await cdp("Page.captureScreenshot", { format: "png", captureBeyondViewport: true,
      clip: { x: 0, y: caja.y, width: 1280, height: Math.min(caja.h, 6000), scale: 1 } });
    writeFileSync(join(dirCapturas, `${prefijo}-1280.png`), Buffer.from(s.result.data, "base64"));
  }
  const columnas = await evaluar(`[...document.querySelectorAll("#vista .cg-rk")].map((c) => ({
    titulo: c.querySelector(".cg-rk-titulo").textContent,
    filas: [...c.querySelectorAll(".cg-rk-fila")].map((f) => {
      const num = f.querySelector(".cg-rk-num"), nd = num.querySelector(".cg-rk-nd"), est = getComputedStyle(num);
      return { marca: f.dataset.marca, num: num.textContent.trim(), sinMenciones: f.classList.contains("sin-menciones"),
        nd: !!nd, title: nd && nd.title, aria: nd && nd.getAttribute("aria-label"),
        color: est.color, tam: est.fontSize };
    }),
  }))`);
  process.stdout.write(JSON.stringify({ columnas }));
  ws.close();
}

main().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exitCode = 1; })
  .finally(() => {
    proc.kill();
    setTimeout(() => { try { rmSync(perfil, { recursive: true, force: true }); } catch { /* sin limpiar */ } }, 300);
  });
