/* Las citas de la ficha MIRADAS en Chrome: «Cómo describen a la marca»
 * (el carrusel de tarjetas por IA) y el detalle de un punto de «Atributos y
 * defectos». Lee de cada cita el texto que se ve, sus negritas y cursivas
 * reales (`strong`/`em`), su estilo computado y si algo del dato se volvió
 * HTML (una imagen, un atributo `onerror` ejecutado).
 *
 *   node citas_formato_arnes_panel.mjs <url-del-panel> <chrome> <marca> [--capturas <dir> <sufijo>]
 *
 * Imprime JSON por stdout; quien asevera es `test_citas_formato_pintadas.py`.
 * Chrome se cierra siempre: `lanzarChrome` registra el cierre y el `finally`
 * de abajo lo fuerza.
 */
import { rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const [url, chrome, marca] = process.argv.slice(2, 5);
const iCap = process.argv.indexOf("--capturas");
const dirCapturas = iCap > 0 ? process.argv[iCap + 1] : null;
const sufijo = iCap > 0 ? process.argv[iCap + 2] || "" : "";

const perfil = perfilTemporal("citas-formato");
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=1280,900", "--remote-debugging-port=0", `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] });
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

/* Lo que se ve de una cita: el texto y su formato real. */
const LEER_CITA = `(c) => {
  const estilo = (n) => { const s = getComputedStyle(n); return { estilo: s.fontStyle, peso: s.fontWeight }; };
  return {
    texto: c.textContent,
    negritas: [...c.querySelectorAll("strong")].map((n) => n.textContent),
    cursivas: [...c.querySelectorAll("em")].map((n) => n.textContent),
    estiloCursiva: [...c.querySelectorAll("em")].map(estilo),
    estiloNegrita: [...c.querySelectorAll("strong")].map(estilo),
    estiloCita: estilo(c),
    elementos: [...c.querySelectorAll("*")].map((n) => n.tagName.toLowerCase()),
  };
}`;

async function main() {
  const p = await esperarPuerto(perfil, proc);
  const lista = await (await fetch(`http://127.0.0.1:${p}/json`)).json();
  const ws = new WebSocket(lista.find((x) => x.type === "page").webSocketDebuggerUrl);
  await new Promise((r, e) => { ws.addEventListener("open", r); ws.addEventListener("error", e); });
  let n = 0;
  const pend = new Map();
  const errores = [];
  ws.addEventListener("message", (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); return; }
    if (m.method === "Runtime.exceptionThrown") errores.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
  });
  const cdp = (method, params = {}) => new Promise((ok) => { const id = ++n; pend.set(id, ok); ws.send(JSON.stringify({ id, method, params })); });
  const evaluar = async (expr) => {
    const r = await cdp("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.result?.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails).slice(0, 2000));
    return r.result.result.value;
  };
  const esperar = async (expr, ms = 40000) => {
    const fin = Date.now() + ms;
    while (Date.now() < fin) { if (await evaluar(`!!(${expr})`).catch(() => false)) return true; await dormir(80); }
    return false;
  };
  const capturaDe = async (nombre, sel, alto) => {
    if (!dirCapturas) return;
    const y = await evaluar(`(() => { const n = document.querySelector(${JSON.stringify(sel)}); if (!n) return null;
      return Math.max(0, n.getBoundingClientRect().top + window.scrollY - 8); })()`);
    if (y === null) return;
    const total = await evaluar("document.documentElement.scrollHeight");
    const s = await cdp("Page.captureScreenshot", { format: "png", captureBeyondViewport: true,
      clip: { x: 0, y, width: await evaluar("window.innerWidth"), height: Math.min(alto, total - y), scale: 1 } });
    writeFileSync(join(dirCapturas, `${nombre}${sufijo}.png`), Buffer.from(s.result.data, "base64"));
  };

  await cdp("Page.enable");
  await cdp("Runtime.enable");
  await cdp("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 2, mobile: false });
  await cdp("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "light" }, { name: "prefers-reduced-motion", value: "reduce" }] });
  await cdp("Page.navigate", { url: `${url}#/marca/${marca}` });
  const listo = await esperar(`document.querySelector("#vista .ficha .cq-describe .cita") && document.querySelector("#vista .ficha .cq-pt")`);
  await evaluar(`(() => { const b = document.querySelector("[data-ck=rechazar]"); if (b) b.click(); })()`);
  for (let i = 0; i < 40 && await evaluar(`!!document.querySelector("#precarga.on")`); i++) await dormir(100);
  await dormir(400);

  const salida = { listo, errores };
  salida.describen = await evaluar(`(() => {
    const leer = ${LEER_CITA};
    return [...document.querySelectorAll("#vista .ficha .cq-describe .cq-cita")].map((t) => ({
      ia: (t.querySelector(".quien .ia") || {}).textContent || null, ...leer(t.querySelector(".cita")) }));
  })()`);
  await capturaDe("tarjetas-describen", "#vista .ficha .cq-describe", 720);

  /* Un punto de «Atributos y defectos»: su cita aparece en el detalle. */
  salida.atributo = await evaluar(`(() => {
    const leer = ${LEER_CITA};
    const b = document.querySelector("#vista .ficha .cq-pt-fila .cq-pt");
    b.scrollIntoView({ block: "center" }); b.click();
    const c = document.querySelector("#vista .ficha .cq-det-ranura .cita");
    return c ? leer(c) : null;
  })()`);
  await dormir(300);
  await capturaDe("atributos-detalle", "#vista .ficha .cq-balanza", 900);

  /* Nada del dato se volvió HTML en la ficha entera. */
  salida.seguridad = await evaluar(`(() => ({
    imagenesEnCitas: document.querySelectorAll("#vista .ficha .cita img, #vista .ficha .cita script, #vista .ficha .cita a").length,
    ejecutado: window.__xss === 1,
  }))()`);
  console.log(JSON.stringify(salida));
  ws.close();
}

let falla = null;
try { await main(); } catch (e) { falla = e; }
finally {
  try { proc.kill("SIGKILL"); } catch { /* ya cerró */ }
  await new Promise((ok) => (proc.exitCode === null && proc.signalCode === null ? proc.once("exit", ok) : ok()));
  for (let i = 0; i < 20; i++) {
    try { rmSync(perfil, { recursive: true, force: true }); break; } catch { await dormir(100); }
  }
}
if (falla) { console.error(falla?.stack || String(falla)); process.exit(1); }
