/* ¿Cuenta Google Analytics cada pantalla del panel, una vez, y solo con permiso?
 *
 * El panel cambia de pantalla sin recargar (las direcciones son fragmentos),
 * así que lo que llega a Analytics es lo que el panel deja en `dataLayer`.
 * Acá se navega el panel REAL en Chrome —clicks, enlaces pegados, Atrás— y se
 * leen los `page_view` que quedaron en la capa. Google no es alcanzable (solo
 * el servidor del test lo es): gtag.js nunca carga, y la capa queda intacta
 * para contarla.
 *
 * Tres personas: la que ya aceptó la analítica, la que todavía no decide (y
 * acepta a mitad de camino) y la que rechazó.
 *
 * Chrome headless por CDP, sin paquetes de npm. Imprime JSON por stdout;
 * quien asevera es pytest.
 */
import { rmSync } from "node:fs";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";
import { instalar } from "./respuestas_stub.mjs";

const base = process.argv[2];
const chrome = process.argv[3];

const perfil = perfilTemporal("analitica-panel");
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=1280,900", "--remote-debugging-port=0",
  `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  // Nada de red: el único host alcanzable es el servidor del test.
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
  "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] }); // stderr: lo lee esperarPuerto

const dormir = (ms) => new Promise((r) => setTimeout(r, ms));
const CLAVE = "segunlaia.cookies";

/* Los `page_view` de la capa y, aparte, cualquier otro evento: un evento que
 * no sea pantalla también sería algo enviado sin que nadie lo pidiera. */
const CAPA = `(() => {
  const capa = (window.dataLayer || []).map((e) => Array.prototype.slice.call(e));
  return {
    vistas: capa.filter((e) => e[0] === "event" && e[1] === "page_view").map((e) => e[2]),
    eventos: capa.filter((e) => e[0] === "event").length,
    configs: capa.filter((e) => e[0] === "config").map((e) => e[2]),
    hash: location.hash,
  };
})()`;

const CLIC_EN_LA_TARJETA = `document.querySelector('#vista .cg-fila[data-categoria="mutuales-seguridad"] .cg-ver').click()`;
const CLIC_EN_MUTUAL = `[...document.querySelectorAll("#vista .cg-desglose .cg-rk-fila")]
  .find((f) => f.textContent.includes("Mutual de Seguridad")).closest("li").querySelector(".cg-rk-ir").click()`;
const CLIC_EN_RESPUESTAS = `document.querySelector("#vista .ficha .rsp-entrada button").click()`;

async function main() {
  const p = await esperarPuerto(perfil, proc);
  const info = await (await fetch(`http://127.0.0.1:${p}/json/list`)).json();
  const ws = new WebSocket(info.find((t) => t.type === "page").webSocketDebuggerUrl);
  await new Promise((ok, mal) => { ws.onopen = ok; ws.onerror = mal; });

  let n = 0;
  const pend = new Map();
  let alEvento = () => {};
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pend.has(msg.id)) { pend.get(msg.id)(msg); pend.delete(msg.id); }
    else alEvento(msg);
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
  alEvento = await instalar(cdp, { bid: "mutual", nombre: "Mutual de Seguridad", category_id: "mutuales-seguridad",
    categoria: { id: "mutuales-seguridad", nombre: "Mutuales de seguridad" }, rubro: "mutuales de seguridad" },
  { artool: true, pedidos: [] });

  async function listo() {
    for (let i = 0; i < 200; i++) {
      const ok = await evaluar(`(() => {
        const v = document.getElementById("vista");
        if (!v) return false;
        return !v.querySelector(".cargando, .rsp-cargando") && v.textContent.trim().length > 0;
      })()`).catch(() => false);
      if (ok) return true;
      await dormir(50);
    }
    return false;
  }
  /* Deja que lo pendiente (la segunda vuelta de `hashchange`, una pintura en
   * cola) termine antes de contar: un duplicado que llega 100 ms tarde
   * también es un duplicado. */
  const asentar = async () => { await listo(); await dormir(300); await listo(); };

  async function pegar(url) {
    await cdp("Page.navigate", { url: "about:blank" });
    await dormir(60);
    await cdp("Page.navigate", { url });
    await asentar();
    return evaluar(CAPA);
  }
  async function decision(valor) {
    await pegar(base + "#/categorias");
    await evaluar(valor === null
      ? `localStorage.removeItem(${JSON.stringify(CLAVE)})`
      : `localStorage.setItem(${JSON.stringify(CLAVE)}, ${JSON.stringify(JSON.stringify({ v: 1, analitica: valor }))})`);
  }
  async function paso(expr) {
    await evaluar(expr);
    await asentar();
    return evaluar(CAPA);
  }
  const mover = async (d) => {
    const h = (await cdp("Page.getNavigationHistory")).result;
    const destino = h.entries[h.currentIndex + d];
    await cdp("Page.navigateToHistoryEntry", { entryId: destino.id });
    for (let i = 0; i < 200; i++) {
      if (await evaluar(`location.href`) === destino.url) break;
      await dormir(25);
    }
    await asentar();
    return evaluar(CAPA);
  };
  const esperarEntrada = async () => {
    for (let i = 0; i < 200 && !(await evaluar(`!!document.querySelector("#vista .ficha .rsp-entrada")`)); i++) await dormir(50);
  };

  const salida = { base };

  /* ── 1 · Aceptó la analítica: un recorrido con clicks y Atrás ──────────── */
  await decision(true);
  const a = salida.aceptada = { pasos: {} };
  a.pasos.raiz = await pegar(base);
  // El logo de la cabecera lleva a la lista de rubros, que ya se está mirando: se repinta, y
  // no es otra pantalla.
  a.pasos.logo = await paso(`document.getElementById("sia-logo").click()`);
  a.pasos.rubro = await paso(CLIC_EN_LA_TARJETA);
  a.pasos.marca = await paso(CLIC_EN_MUTUAL);
  // Comparar con otra marca no es otra pantalla.
  a.pasos.comparar = await paso(`verMarca("mutual", null, { vs: "achs" })`);
  await esperarEntrada();
  a.pasos.respuestas = await paso(CLIC_EN_RESPUESTAS);
  // Cambiar de pregunta tampoco.
  a.pasos.pregunta = await paso(`(() => { const s = document.getElementById("rsp-pregunta");
    s.value = "2.2"; s.dispatchEvent(new Event("change")); })()`);
  a.pasos.celda = await paso(`verCelda("mutual", "gemini")`);
  a.pasos.atras1 = await mover(-1);
  a.pasos.atras2 = await mover(-1);

  /* Enlaces pegados en un documento limpio: una pantalla cada uno. */
  a.pegadas = {};
  for (const [clave, sufijo] of [
    ["marca", "#/marca/mutual"],
    ["rubro", "#/categoria/mutuales-seguridad"],
    ["viejo", "#/ranking?categoria=mutuales-seguridad"],
    ["inexistente", "#/categoria/no-existe"],
  ]) a.pegadas[clave] = await pegar(base + sufijo);

  /* ── 2 · Sin decisión: navega, y acepta mirando la ficha ───────────────── */
  await decision(null);
  const s = salida.sinDecision = {};
  await pegar(base);
  await paso(CLIC_EN_LA_TARJETA);
  s.antes = await paso(CLIC_EN_MUTUAL);
  s.despues = await paso(`document.querySelector('[data-ck="aceptar"]').click()`);
  s.siguiente = await paso(`verCategoria("mutuales-seguridad")`);

  /* ── 3 · Rechazó ───────────────────────────────────────────────────────── */
  await decision(false);
  await pegar(base);
  await paso(CLIC_EN_LA_TARJETA);
  salida.rechazada = await paso(CLIC_EN_MUTUAL);

  process.stdout.write(JSON.stringify(salida, null, 1));
  ws.close();
}

/* La limpieza NO puede voltear el test (Chrome escribe el perfil unos
 * milisegundos después del SIGKILL). */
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
