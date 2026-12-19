/* Mira la ARAÑA del panel de producto en un navegador de verdad.
 *
 * **Por qué no alcanza con los otros arneses.** `test_front.py` lee el
 * texto del JS y `test_front_ejecutado.py` lo ejecuta contra un DOM de
 * juguete: ninguno de los dos tiene geometría. Un test que cuente seis
 * `<polygon>` en el `<svg>` pasa con el gráfico al revés, con los vértices
 * corridos y con la serie de atrás tapando a la principal.
 *
 * Lo que este arnés trae, y que sólo un navegador sabe:
 *
 * 1. **Dónde quedó cada vértice**, en unidades del `viewBox`, contra el
 *    anillo de afuera —que es el 100— y contra el centro —que es el 0—.
 *    Quien asevera es pytest, contra el payload que este mismo arnés pidió.
 * 2. **Qué quedó encima.** En SVG pinta primero lo que está primero, y la
 *    serie tenue tiene que ir ANTES. Puesta después el gráfico se ve bien
 *    igual y contesta otra pregunta: es la propiedad que falla en silencio.
 *    Se mide con `elementsFromPoint`, que es el propio orden de pintado del
 *    navegador, y además con una captura de pantalla.
 * 3. **Qué pasa en una pantalla angosta**, donde el rótulo del eje no entra.
 *
 * Chrome headless por CDP, sin un solo paquete de npm: `WebSocket` es
 * global desde Node 22. Imprime JSON por stdout.
 *
 *   node arana_arnes_panel.mjs <url> <chrome> <marca,marca,…>
 */
import { mkdtempSync, readFileSync, rmSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const url = process.argv[2];
const chrome = process.argv[3];
const marcas = (process.argv[4] || "").split(",").filter(Boolean);
const ANCHO_ANGOSTO = 380;

const perfil = perfilTemporal("arana-panel");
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

/* Todo lo que se puede medir de una araña ya pintada.
 *
 * Las coordenadas van en DOS sistemas y los dos hacen falta: las del
 * `viewBox` son las que se comparan contra el valor del payload —ahí el
 * radio es una constante del dibujo— y las de pantalla son las que hacen
 * falta para preguntarle al navegador qué hay encima y para leer un píxel
 * de la captura. La conversión la hace `getScreenCTM`, que es la del propio
 * navegador: calcularla a mano sería reimplementar `preserveAspectRatio`.
 */
const MEDIDOR = `(() => {
  const svg = document.querySelector("#vista svg.arana");
  if (!svg) return null;
  const ctm = svg.getScreenCTM();
  const aPantalla = (x, y) => {
    const p = svg.createSVGPoint(); p.x = x; p.y = y;
    const q = p.matrixTransform(ctm);
    return [q.x, q.y];
  };
  const puntosDe = (poly) => (poly.getAttribute("points") || "").trim().split(/\\s+/)
    .map((par) => par.split(",").map(Number));
  const grupos = [...svg.children].filter((n) => n.classList.contains("arana-serie"));
  const serie = (g) => {
    const poly = g.querySelector("polygon");
    const cs = getComputedStyle(poly);
    return {
      clase: g.getAttribute("class"),
      indice: [...svg.children].indexOf(g),
      puntos: puntosDe(poly),
      trazo: cs.stroke, relleno: cs.fill, guiones: cs.strokeDasharray,
      vertices: [...g.querySelectorAll(".arana-vertice")].map((v) => {
        const b = v.getBBox();
        const cx = b.x + b.width / 2, cy = b.y + b.height / 2;
        return {
          etiqueta: v.tagName, clase: v.getAttribute("class"),
          centro: [cx, cy], pantalla: aPantalla(cx, cy),
          titulo: v.querySelector("title")?.textContent || null,
          relleno: getComputedStyle(v).fill,
        };
      }),
    };
  };
  const borde = svg.querySelector(".arana-borde");
  const texto = (sel) => [...svg.querySelectorAll(sel)].map((t) => ({
    texto: t.textContent,
    visible: getComputedStyle(t).display !== "none",
  }));
  const r = svg.getBoundingClientRect();
  return {
    viewBox: svg.getAttribute("viewBox"),
    papel: getComputedStyle(svg.closest(".tarjeta") || document.body).backgroundColor,
    caja: { x: r.x, y: r.y, w: r.width, h: r.height },
    /* Lo que se dibuja (el borde y los rótulos visibles): en el teléfono el SVG se
     * recorta a propósito con márgenes negativos, y su caja incluye margen vacío. */
    dibujo: (() => {
      const nodos = [borde, ...[...svg.querySelectorAll("text")].filter((t) => getComputedStyle(t).display !== "none")].filter(Boolean);
      const rs = nodos.map((n) => n.getBoundingClientRect());
      return rs.length ? { x: Math.min(...rs.map((q) => q.left)), derecha: Math.max(...rs.map((q) => q.right)) } : null;
    })(),
    borde: puntosDe(borde),
    anillos: svg.querySelectorAll(".arana-anillo").length,
    radios: svg.querySelectorAll(".arana-radio").length,
    rotulosAnillos: [...svg.querySelectorAll("text.arana-anillo-v")].map((t) => t.textContent),
    notaEscala: document.querySelector("#vista .escala-ajustada") ? document.querySelector("#vista .escala-ajustada").textContent : null,
    series: grupos.map(serie),
    nombres: texto(".arana-nombre"),
    ordinales: texto(".arana-ordinal"),
    tituloSvg: svg.querySelector("title")?.textContent || null,
    rol: svg.getAttribute("role"),
    tabla: {
      cabeceras: [...document.querySelectorAll("#vista .arana-tabla thead th")]
        .map((h) => ({ texto: h.textContent, visible: getComputedStyle(h).display !== "none" })),
      filas: [...document.querySelectorAll("#vista .arana-tabla tbody tr")]
        .map((f) => [...f.children].map((c) => ({
          texto: c.textContent, clase: c.getAttribute("class") || "",
          visible: getComputedStyle(c).display !== "none",
        }))),
    },
    leyenda: [...document.querySelectorAll("#vista .arana-entrada")]
      .map((e) => e.textContent.trim()),
    notas: [...document.querySelectorAll("#vista .arana-pie p")]
      .map((p) => ({ texto: p.textContent, clase: p.getAttribute("class") })),
    desborda: document.documentElement.scrollWidth > window.innerWidth + 1,
    anchoVentana: window.innerWidth,
  };
})()`;

/* Qué elemento del gráfico quedó ARRIBA en cada vértice de la serie de la
 * marca. Es el orden de pintado medido por el propio navegador: su hit
 * testing recorre la pila de arriba hacia abajo. Si la serie tenue se
 * pintara después, sería ella la que aparece primero acá. */
const ENCIMA = `((puntos) => puntos.map(([x, y]) => {
  const pila = document.elementsFromPoint(x, y)
    .filter((n) => n.closest && n.closest("svg.arana"));
  const g = pila.map((n) => n.closest(".arana-serie"))
    .find((n) => n) || null;
  return {
    primero: pila[0] ? pila[0].getAttribute("class") : null,
    serie: g ? g.getAttribute("class") : null,
  };
}))`;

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
  await cdp("Page.navigate", { url });
  for (let i = 0; i < 200 && !eventos.includes("Page.loadEventFired"); i++) await dormir(50);
  for (let i = 0; i < 100; i++) {
    if (await evaluar(`!!document.querySelector("#vista .fila, #vista .cg-fila, #vista .vacio")`)) break;
    await dormir(100);
  }

  /* Las series de la ficha se mueven al entrar y al cambiar: se mide cuando
   * terminaron (`<html data-moviendo>` se quita al llegar a su valor final). */
  const quieta = async () => {
    for (let i = 0; i < 100; i++) {
      if (!(await evaluar(`!!document.documentElement.dataset.moviendo`))) return;
      await dormir(50);
    }
  };
  const verFicha = async (bid) => {
    await evaluar(`verMarca(${JSON.stringify(bid)})`);
    for (let i = 0; i < 100; i++) {
      if (!(await evaluar(`!!document.querySelector("#vista .cargando")`))) break;
      await dormir(80);
    }
    // El gráfico tiene que estar DENTRO de la ventana: lo que se mide
    // después son coordenadas de pantalla y píxeles de una captura, y los
    // dos dejan de significar algo si el elemento quedó fuera del viewport.
    await evaluar(`(() => {
      const s = document.querySelector("#vista svg.arana");
      if (s) s.scrollIntoView({ block: "center" });
    })()`);
    await dormir(250);
    await quieta();
  };

  const salida = { marcas: {}, escala: await evaluar(`window.devicePixelRatio`) };

  for (const bid of marcas) {
    await verFicha(bid);
    const payload = await evaluar(`pedir(${JSON.stringify("/api/marca/" + bid)})`);
    const medido = await evaluar(MEDIDOR);
    let encima = null;
    if (medido) {
      const propia = medido.series.find((s) => s.clase.includes("arana-propia"));
      const pts = JSON.stringify(propia.vertices.map((v) => v.pantalla));
      encima = await evaluar(`${ENCIMA}(${pts})`);
    }
    const cap = (await cdp("Page.captureScreenshot", { format: "png" })).result.data;
    salida.marcas[bid] = { payload, medido, encima, captura: cap };
  }

  /* ── La pantalla angosta ──────────────────────────────────────────────
   * El rótulo del eje no entra a este ancho: el SVG escala entero, así que
   * achicarlo achica también la letra. Lo que tiene que pasar es que el eje
   * pase a decir su ordinal y que la tabla lo repita — no que el gráfico se
   * recorte ni que la página gane scroll horizontal. */
  await cdp("Emulation.setDeviceMetricsOverride", {
    width: ANCHO_ANGOSTO, height: 900, deviceScaleFactor: 1, mobile: false,
  });
  await dormir(200);
  await verFicha(marcas[0]);
  salida.angosta = await evaluar(MEDIDOR);
  salida.anchoAngosto = ANCHO_ANGOSTO;
  salida.capturaAngosta =
    (await cdp("Page.captureScreenshot", { format: "png" })).result.data;
  await cdp("Emulation.clearDeviceMetricsOverride");

  process.stdout.write(JSON.stringify(salida));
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
