/* El pie público del panel, MIRADO en Chrome.
 *
 * Chrome headless por CDP. Abre el panel y devuelve por stdout qué muestra el
 * pie: su texto, si se ve y los atributos del enlace del crédito. Quien
 * asevera es `test_pie_navegador.py`.
 *
 *   node pie_arnes_panel.mjs <url-del-panel> <chrome>
 */
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const [url, chrome] = process.argv.slice(2, 4);
const perfil = perfilTemporal("pie");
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
  await cdp("Page.enable");
  await cdp("Runtime.enable");
  await cdp("Page.navigate", { url });
  const fin = Date.now() + 40000;
  while (Date.now() < fin && !await evaluar(`!!document.querySelector("footer.pie-legal")`)) await dormir(80);
  await dormir(600);
  const salida = await evaluar(`(() => {
    const pie = document.querySelector("footer.pie-legal");
    if (!pie) return { pie: null };
    const a = pie.querySelector(".pie-credito a");
    return {
      pie: pie.innerText,
      visible: pie.getClientRects().length > 0 && getComputedStyle(pie).visibility !== "hidden",
      enlace: a && { href: a.href, texto: a.innerText.trim(), rel: a.getAttribute("rel"),
                     target: a.getAttribute("target"), visible: a.getClientRects().length > 0 },
    };
  })()`);
  process.stdout.write(JSON.stringify(salida));
  ws.close();
}

/* Chrome no sobrevive al arnés: `lanzarChrome` lo cierra al salir, por señal o por error. */
main().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exitCode = 1; })
  .finally(() => { try { proc.kill("SIGKILL"); } catch { /* ya terminó */ } });
