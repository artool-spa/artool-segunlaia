/* Mira en un navegador de verdad el chip del veredicto de la invariante.
 *
 * **Por qué Chrome y no el DOM de juguete de `front_arnes.mjs`.** Lo que
 * este chip tiene que cumplir es de PINTURA y de SECUENCIA, y ninguna de
 * las dos se puede comprobar leyendo el payload:
 *
 * 1. *Que se vea.* El chip se pide DESPUÉS de la primera pantalla, sin
 *    `await` y sin que su falla tumbe nada. Un nodo que queda `hidden`
 *    porque la promesa nunca resolvió, o que la cascada dejó con alto
 *    cero, está en el DOM y no dice nada. `getBoundingClientRect` ya
 *    incluye lo que el navegador decidió.
 * 2. *Que el alcance esté a un hover.* El chip afirma UNA propiedad
 *    concreta; sin el alcance a mano se lee como «el panel está bien»,
 *    que es más ancho que lo que se midió. Eso es un atributo del nodo
 *    pintado, no una línea del servidor.
 *
 * Y una tercera, que es la que obliga a mirar el ORDEN de las llamadas:
 * `/api/validacion` corre las invariantes completas contra BigQuery y no
 * puede ir delante del contenido. Acá se registran las rutas pedidas, en
 * orden, interceptando `fetch` antes de que la página cargue.
 *
 * Chrome headless por CDP, sin un solo paquete de npm: `WebSocket` es
 * global desde Node 22. Imprime JSON por stdout; quien asevera es pytest.
 */
import { mkdtempSync, readFileSync, rmSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const url = process.argv[2];
const chrome = process.argv[3];

const perfil = perfilTemporal("veredicto-panel");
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

const puerto = () => esperarPuerto(perfil, proc);

/* Lo que se le pregunta al bloque del veredicto.
 *
 * `seVe` es la pregunta entera y no `!hidden`: un nodo puede no estar
 * oculto y haber quedado igualmente invisible —alto cero, `visibility`,
 * `display: none` heredado de un ancestro—. */
const BLOQUE = `(() => {
  const n = document.getElementById("veredicto");
  if (!n) return null;
  const c = n.querySelector(".chip");
  const r = n.getBoundingClientRect();
  const cs = getComputedStyle(n);
  const ccs = c ? getComputedStyle(c) : null;
  return {
    hidden: !!n.hidden,
    /* EL TEXTO TAL CUAL SE VE. Es lo que se pega en el reporte: si el
     * rótulo dijera algo más ancho que lo medido, se vería acá. */
    texto: c ? c.textContent.trim() : null,
    title: c ? c.getAttribute("title") : null,
    aria: c ? c.getAttribute("aria-label") : null,
    aviso: c ? c.classList.contains("aviso") : null,
    fontPx: parseFloat(cs.fontSize),
    cursor: ccs ? ccs.cursor : null,
    arriba: r.top, alto: r.height, ancho: r.width,
    seVe: cs.display !== "none" && cs.visibility !== "hidden" &&
          r.width > 0 && r.height > 0,
  };
})()`;

async function main() {
  const p = await puerto();
  const info = await (await fetch(`http://127.0.0.1:${p}/json/list`)).json();
  const blanco = info.find((t) => t.type === "page");
  const ws = new WebSocket(blanco.webSocketDebuggerUrl);
  await new Promise((ok, mal) => { ws.onopen = ok; ws.onerror = mal; });

  let n = 0;
  const pend = new Map();
  const eventos = [];
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pend.has(msg.id)) { pend.get(msg.id)(msg); pend.delete(msg.id); }
    else if (msg.method) eventos.push(msg.method);
  };
  const cdp = (method, params = {}) => new Promise((ok) => {
    const id = ++n; pend.set(id, ok);
    ws.send(JSON.stringify({ id, method, params }));
  });
  const evaluar = async (expr) => {
    const r = await cdp("Runtime.evaluate", {
      expression: expr, returnByValue: true, awaitPromise: true,
    });
    if (r.result?.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails));
    return r.result.result.value;
  };

  await cdp("Page.enable");
  await cdp("Runtime.enable");
  /* El espía de `fetch` se instala ANTES de que exista el documento: si se
   * instalara después de cargar, las llamadas del arranque —que son las
   * que importan— ya habrían pasado sin registrarse. */
  await cdp("Page.addScriptToEvaluateOnNewDocument", {
    source: `window.__rutas = [];
      const _f = window.fetch;
      window.fetch = function (u, o) { window.__rutas.push(String(u)); return _f(u, o); };`,
  });
  await cdp("Page.navigate", { url });
  for (let i = 0; i < 200 && !eventos.includes("Page.loadEventFired"); i++) await dormir(50);

  // La pantalla cargada la declara un tile de marca en la grilla. El chip
  // viene DESPUÉS de eso, así que se espera por el chip —no por la grilla—
  // antes de mirar.
  for (let i = 0; i < 200; i++) {
    const listo = await evaluar(`!!document.querySelector("#veredicto .chip")`);
    if (listo) break;
    await dormir(100);
  }

  const salida = { alturaVentana: await evaluar(`window.innerHeight`) };
  salida.rutas = await evaluar(`window.__rutas`);
  salida.veredicto = await evaluar(BLOQUE);
  salida.corrida = await evaluar(
    `(() => { const n = document.getElementById("corrida");
              return n ? n.textContent.trim() : null; })()`);

  /* El encabezado es `position: sticky`. «Visible al cargar» y «visible
   * mientras se usa el panel» son dos propiedades distintas, y la que
   * detecta algo es la segunda. La ventana se achica ANTES de bajar: con
   * el fixture chico la página entra entera y `scrollTo` no movería nada,
   * que es el verde que se consigue no haciendo la pregunta. */
  await cdp("Emulation.setDeviceMetricsOverride", {
    width: 1280, height: 260, deviceScaleFactor: 1, mobile: false,
  });
  await dormir(200);
  await evaluar(`window.scrollTo(0, document.body.scrollHeight)`);
  await dormir(300);
  salida.trasBajar = {
    desplazamiento: await evaluar(`window.scrollY`),
    veredicto: await evaluar(BLOQUE),
  };
  await cdp("Emulation.clearDeviceMetricsOverride");

  /* Y en una ventana de teléfono: un chip que se cae del encabezado o que
   * un `@media` esconde deja de decir nada justo donde más se mira de
   * paso. */
  await cdp("Emulation.setDeviceMetricsOverride", {
    width: 390, height: 844, deviceScaleFactor: 2, mobile: true,
  });
  await dormir(300);
  salida.enTelefono = await evaluar(BLOQUE);
  await cdp("Emulation.clearDeviceMetricsOverride");

  process.stdout.write(JSON.stringify(salida, null, 1));
  ws.close();
}

/* La limpieza NO puede voltear el test: Chrome sigue escribiendo su perfil
 * unos milisegundos después del SIGKILL y un `rmSync` inmediato explota con
 * ENOTEMPTY — un falso rojo intermitente con el JSON ya impreso. */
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
