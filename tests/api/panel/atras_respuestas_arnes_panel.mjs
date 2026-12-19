/* Los dos «atrás» de la página de respuestas, MIRADOS en Chrome: el botón
 * «Volver» de la cabecera y el atrás del navegador, entrando desde la ficha
 * y entrando directo por la dirección. También la miga de la marca.
 * Las respuestas las contesta `respuestas_stub.mjs` en la red.
 * Imprime JSON por stdout; quien asevera es `test_respuestas_atras_pintado.py`.
 *
 *   node atras_respuestas_arnes_panel.mjs <url-del-panel> <chrome> <marca> <rubro> [--capturas <dir>]
 */
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";
import { instalar } from "./respuestas_stub.mjs";

const [url, chrome, marca, rubro] = process.argv.slice(2, 6);
const iCap = process.argv.indexOf("--capturas");
const dirCapturas = iCap > 0 ? process.argv[iCap + 1] : null;
const perfil = perfilTemporal("atras-respuestas");
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=1366,900", "--remote-debugging-port=0", `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] });
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

const BOTON = `(() => { const b = document.getElementById("volver-rubros"); const r = b.getBoundingClientRect();
  return { visible: !b.hidden && r.width > 0, texto: b.textContent.trim(), titulo: b.title, nombre: b.getAttribute("aria-label"), seVe: b.innerText.trim(),
    dentro: r.left >= 0 && r.right <= innerWidth,
    /* El borde del logo dibujado (su contenido), no el de su caja: la caja puede encogerse y el dibujo seguir de largo. */
    pisaElLogo: (() => { const g = document.getElementById("sia-logo"), l = g.getBoundingClientRect();
      const fin = Math.max(l.right, ...[...g.children].map((c) => c.getBoundingClientRect().right)); return r.width > 0 && r.left < fin - 1; })(), sobra: document.documentElement.scrollWidth - innerWidth }; })()`;

async function main() {
  const p = await esperarPuerto(perfil, proc);
  const lista = await (await fetch(`http://127.0.0.1:${p}/json`)).json();
  const ws = new WebSocket(lista.find((x) => x.type === "page").webSocketDebuggerUrl);
  await new Promise((r, e) => { ws.addEventListener("open", r); ws.addEventListener("error", e); });
  let n = 0;
  const pend = new Map();
  const errores = [];
  let responder = () => {};
  ws.addEventListener("message", (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); return; }
    if (m.method === "Runtime.exceptionThrown") errores.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
    else responder(m);
  });
  const cdp = (method, params = {}) => new Promise((ok) => { const id = ++n; pend.set(id, ok); ws.send(JSON.stringify({ id, method, params })); });
  const evaluar = async (expr) => {
    const r = await cdp("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.result?.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails).slice(0, 2000));
    return r.result.result.value;
  };
  const esperar = async (expr, ms = 20000) => {
    const fin = Date.now() + ms;
    while (Date.now() < fin) { if (await evaluar(`!!(${expr})`).catch(() => false)) return true; await dormir(80); }
    return false;
  };
  const ancho = (w) => cdp("Emulation.setDeviceMetricsOverride", { width: w, height: 900, deviceScaleFactor: 1, mobile: w < 600 });
  const EN_RESPUESTAS = "document.querySelector('#vista .rsp-tarjeta, #vista .rsp-vacio')";
  const EN_FICHA = "document.querySelector('#vista .ficha .indice') && !document.querySelector('#vista .rsp')";
  /* Una carga nueva, con `about:blank` como página anterior. */
  const entrar = async (hash, listo) => {
    await cdp("Page.navigate", { url: "about:blank" });
    await dormir(150);
    await cdp("Page.navigate", { url: `${url}${hash}` });
    await esperar(listo);
    await dormir(400);
  };
  /* Como el botón del navegador: fuera de la página (si vuelve a otro documento, la evaluación no muere a medias). */
  const atras = async (listo) => { await evaluar("setTimeout(() => history.back(), 0), true"); await dormir(600); if (listo) await esperar(listo); await dormir(300); };
  const donde = () => evaluar("location.href.startsWith('about:') ? 'about:blank' : location.hash");

  await cdp("Page.enable");
  await cdp("Runtime.enable");
  const d = await (await fetch(`${url.replace(/\/panel$/, "")}/api/marca/${marca}`, { headers: { Authorization: "Bearer x" } })).json();
  responder = await instalar(cdp, { bid: marca, nombre: d.nombre, category_id: d.category_id, categoria: d.categoria, rubro: d.categoria.nombre.toLowerCase() },
    { artool: true, pedidos: [] });
  const s = { nombre: d.nombre };
  await ancho(1366);
  /* La portada contesta las cookies una vez (quedan en el perfil). */
  await entrar("#/categorias", "document.querySelector('[data-ck=rechazar]') || document.querySelector('#vista .cg-fila')");
  await evaluar(`(() => { const b = document.querySelector("[data-ck=rechazar]"); if (b) b.click(); })()`);

  /* 1 · Directo por la dirección, con rubro: el botón dice adónde lleva y lleva a la ficha con su rubro. */
  await entrar(`#/marca/${marca}/respuestas?categoria=${rubro}`, EN_RESPUESTAS);
  s.directo = { boton: await evaluar(BOTON) };
  if (dirCapturas) writeFileSync(join(dirCapturas, "respuestas-1366.png"), Buffer.from((await cdp("Page.captureScreenshot", { format: "png" })).result.data, "base64"));
  await evaluar(`document.getElementById("volver-rubros").click()`);
  await esperar(EN_FICHA); await dormir(300);
  s.directo.trasBoton = await donde();
  /* El atrás del navegador vuelve a las respuestas y, otra vez, a la página de antes. */
  await atras(EN_RESPUESTAS);
  s.directo.atras1 = await donde();
  await atras();
  s.directo.atras2 = await donde();

  /* 2 · Desde la ficha: el atrás del navegador vuelve a la ficha, con su rubro. */
  await entrar(`#/marca/${marca}?categoria=${rubro}`, EN_FICHA);
  /* El botón llega con la zona cualitativa, DESPUÉS de la ficha (`await cargarCualitativa`): se espera, no se supone. */
  if (!(await esperar("document.querySelector('#vista .rsp-entrar')"))) throw new Error("el botón «Leer las respuestas completas» no apareció en la ficha");
  await evaluar(`document.querySelector("#vista .rsp-entrar").click()`);
  await esperar(EN_RESPUESTAS); await dormir(300);
  s.desdeFicha = { en: await donde() };
  await atras(EN_FICHA);
  s.desdeFicha.atras = await donde();

  /* 3 · Directo sin rubro: el botón lleva a la ficha sin rubro. */
  await entrar(`#/marca/${marca}/respuestas`, EN_RESPUESTAS);
  await evaluar(`document.getElementById("volver-rubros").click()`);
  await esperar(EN_FICHA); await dormir(300);
  s.sinRubro = await donde();

  /* 4 · La miga de la marca lleva a su ficha. */
  await entrar(`#/marca/${marca}/respuestas?categoria=${rubro}`, EN_RESPUESTAS);
  s.migas = await evaluar(`[...document.querySelectorAll("#migas > :not(.sep)")].map((n) => n.textContent.trim())`);
  await evaluar(`[...document.querySelectorAll("#migas button")].find((b) => b.textContent.trim() === ${JSON.stringify(d.nombre)}).click()`);
  await esperar(EN_FICHA); await dormir(300);
  s.miga = await donde();

  /* 5 · Al salir de las respuestas, el botón vuelve a ser el de los rubros. */
  await evaluar(`document.getElementById("sia-logo").click()`);
  await esperar("document.querySelector('#vista .cg-fila')"); await dormir(300);
  s.fuera = await evaluar(BOTON);

  /* 6 · Anchos angostos: el botón cabe y no hay scroll de lado. */
  s.anchos = {};
  for (const w of [360, 390, 480, 768, 1024]) {
    await ancho(w);
    await entrar(`#/marca/${marca}/respuestas?categoria=${rubro}`, EN_RESPUESTAS);
    s.anchos[w] = await evaluar(BOTON);
    if (dirCapturas) writeFileSync(join(dirCapturas, `respuestas-${w}.png`), Buffer.from((await cdp("Page.captureScreenshot", { format: "png" })).result.data, "base64"));
  }
  s.errores = errores;
  console.log(JSON.stringify(s));
}

main().catch((e) => { console.error(e && e.stack || e); process.exitCode = 1; })
  .finally(() => { try { proc.kill(); } catch { /* ya cerró */ } setTimeout(() => { try { rmSync(perfil, { recursive: true, force: true }); } catch { /* nada */ } process.exit(); }, 300); });
