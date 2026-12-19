/* El panel dentro del back-office, MIRADO en Chrome, y el panel público para
 * comparar.
 *
 *   node interno_arnes_panel.mjs <url-del-panel> <chrome> <marca> <rubro> [--capturas <dir>]
 *
 * Recorre la lista de rubros, un rubro, la ficha de una marca y sus
 * respuestas. Anota TODA petición que el navegador hace al mismo origen
 * (`Network.requestWillBeSent`, incluidas las que contesta el stub de las
 * respuestas), cuántas columnas tiene la grilla de rubros a varios anchos, qué
 * completa el panel en el evento `cabecera:medicion` y si la cabecera común
 * se montó. Imprime JSON; quien asevera es `test_panel_interno_navegador.py`.
 */
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";
import { instalar } from "./respuestas_stub.mjs";

const [url, chrome, marca, rubro] = process.argv.slice(2, 6);
const iCap = process.argv.indexOf("--capturas");
const dirCapturas = iCap > 0 ? process.argv[iCap + 1] : null;
/* Alrededor de cada corte de la grilla interna (620/621, 900/901, 1199/1200, 1439/1440). */
export const ANCHOS = [390, 620, 621, 900, 901, 1199, 1200, 1439, 1440, 1600];

const perfil = perfilTemporal("panel-interno");
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=1366,900", "--remote-debugging-port=0", `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] });
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

async function main() {
  const p = await esperarPuerto(perfil, proc);
  const pags = await (await fetch(`http://127.0.0.1:${p}/json`)).json();
  const ws = new WebSocket(pags.find((x) => x.type === "page").webSocketDebuggerUrl);
  await new Promise((r, e) => { ws.addEventListener("open", r); ws.addEventListener("error", e); });
  const origen = new URL(url).origin;
  let n = 0;
  const pend = new Map();
  const errores = [];
  const pedidos = [];
  let responder = null;
  ws.addEventListener("message", (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); }
    if (m.method === "Runtime.exceptionThrown") errores.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
    if (m.method === "Runtime.consoleAPICalled" && m.params.type === "error") errores.push("console.error: " + m.params.args.map((a) => a.value ?? a.description).join(" "));
    if (m.method === "Network.requestWillBeSent") {
      const u = m.params.request.url;
      if (u.startsWith(origen + "/")) pedidos.push(u.slice(origen.length).replace(/[?#].*$/, ""));
    }
    if (responder) responder(m);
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
  const ancho = async (w) => {
    await cdp("Emulation.setDeviceMetricsOverride", { width: w, height: 900, deviceScaleFactor: 1, mobile: w < 700 });
    await dormir(200);
  };
  const captura = async (nombre) => {
    if (!dirCapturas) return;
    const s = await cdp("Page.captureScreenshot", { format: "png" });
    writeFileSync(join(dirCapturas, `${nombre}.png`), Buffer.from(s.result.data, "base64"));
  };
  /* El evento de la cabecera, como lo emite ella: sin rubro ni marca. */
  const cambio = () => evaluar(`(() => {
    const d = { desde: "a", hasta: "b", rubro: null, marca: null };
    window.dispatchEvent(new CustomEvent("cabecera:medicion", { detail: d, cancelable: true }));
    return d;
  })()`);

  await cdp("Page.enable");
  await cdp("Runtime.enable");
  await cdp("Network.enable");
  await cdp("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
  const d = await (await fetch(`${url.replace(/\/panel$/, "")}/api/marca/${marca}`, { headers: { Authorization: "Bearer x" } })).json();
  responder = await instalar(cdp, { bid: marca, nombre: d.nombre, category_id: d.category_id, categoria: d.categoria, rubro: d.categoria.nombre.toLowerCase() },
    { artool: true, pedidos: [] });

  const salida = { columnas: {}, desborde: {} };
  await ancho(1366);
  await cdp("Page.navigate", { url });
  salida.lista = await esperar("document.querySelector('#vista .cg-lista .cg-fila')");
  await dormir(600);
  /* Si hay aviso de cookies (sitio público), se rechaza para que no tape. */
  await evaluar(`(() => { const b = document.querySelector("[data-ck=rechazar]"); if (b) b.click(); })()`);
  salida.cabecera = await evaluar(`({
    modo: document.documentElement.getAttribute("data-modo"),
    comun: document.documentElement.getAttribute("data-cabecera"),
    montada: window.__montada || null,
    propiaVisible: getComputedStyle(document.querySelector("header.cabecera")).display !== "none",
    enlacesPublicos: [...document.querySelectorAll(".sia-historia, .sia-metodologia, .sia-web-empresa")]
      .filter((n) => n.getClientRects().length).length,
    pie: (document.querySelector("footer") || {}).innerText || "",
    titulo: (document.querySelector("#vista .cg-titulo") || {}).innerText || "",
    cuantas: [...document.querySelectorAll("#vista .cg-cuantas")].map((x) => x.textContent).slice(0, 3),
  })`);
  /* Rubros publicados y candidatos: clase, borde y fondo de cada tarjeta, y la leyenda. */
  salida.publicacion = await evaluar(`({
    filas: [...document.querySelectorAll("#vista .cg-lista .cg-fila")].map((f) => {
      const cs = getComputedStyle(f);
      return { categoria: f.dataset.categoria,
        clases: [...f.classList].filter((c) => c === "cg-publicado" || c === "cg-candidato"),
        borde: cs.borderTopWidth === "0px" ? "none" : cs.borderTopStyle, fondo: cs.backgroundColor };
    }),
    leyenda: [...document.querySelectorAll("#vista .cg-marcas li")].map((x) => x.textContent),
  })`);
  /* Capturas de la grilla en los dos temas, en escritorio y en teléfono. */
  if (dirCapturas) {
    for (const tema of ["claro", "oscuro"]) {
      await evaluar(`window.temaPanel ? window.temaPanel.elegir(${JSON.stringify(tema)}) : document.documentElement.setAttribute("data-tema", ${JSON.stringify(tema)})`);
      for (const w of [1280, 390]) {
        await ancho(w);
        await dormir(300);
        await captura(`grilla-${w}-${tema}-v3`);
      }
    }
    await evaluar(`window.temaPanel ? window.temaPanel.elegir("claro") : document.documentElement.setAttribute("data-tema", "claro")`);
  }
  for (const w of ANCHOS) {
    await ancho(w);
    salida.columnas[w] = await evaluar(`getComputedStyle(document.querySelector("#vista .cg-lista")).gridTemplateColumns.split(" ").length`);
    salida.desborde[w] = await evaluar("document.documentElement.scrollWidth - window.innerWidth");
    if (w === 1440 || w === 1439 || w === 390) await captura(`lista-${w}`);
  }
  await ancho(1366);
  salida.cambioEnLista = await cambio();

  await evaluar(`location.hash = "#/categoria/${rubro}"`);
  salida.rubro = await esperar("document.querySelector('#vista .cg-rk-lista')");
  await dormir(400);
  salida.cambioEnRubro = await cambio();

  await evaluar(`location.hash = "#/marca/${marca}"`);
  salida.ficha = await esperar("document.querySelector('#vista .ficha .cq-datos')");
  await dormir(800);
  salida.cambioEnFicha = await cambio();
  await captura("ficha");

  await evaluar(`location.hash = "#/marca/${marca}/respuestas"`);
  salida.respuestas = await esperar(`(() => { const v = document.getElementById("vista");
    return !!v && !v.querySelector(".cargando, .rsp-cargando") && !!v.querySelector(".rsp-tarjeta, .rsp-vacio, .rsp-error, .rsp-plat"); })()`);
  await dormir(800);
  salida.iconos = await evaluar(`document.querySelectorAll("#vista use").length`);
  if (!salida.respuestas) salida.vistaRespuestas = await evaluar(`document.getElementById("vista").innerText.slice(0, 400)`);
  salida.volverVisible = await evaluar(`(() => { const b = document.getElementById("volver-rubros");
    return !!b && b.getClientRects().length > 0; })()`);

  salida.pedidos = [...new Set(pedidos)].sort();
  salida.errores = errores;
  process.stdout.write(JSON.stringify(salida));
  ws.close();
}

/* Chrome no sobrevive al arnés: `lanzarChrome` lo cierra al salir, por señal o por error. */
main().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exitCode = 1; })
  .finally(() => { try { proc.kill("SIGKILL"); } catch { /* ya terminó */ } });
