/* Mira el tutorial con cursor de la ficha (static/tutorial.js) en un navegador de verdad,
 * contra la app real del panel con el store de Banca.
 *
 *   node tutorial_arnes_panel.mjs <url> <chrome> <marca> <vs> [--capturas <carpeta>]
 *
 * Siete situaciones, cada una en un documento limpio (ventana de 1280 × 2600 para que
 * la araña, la franja y las barras estén a la vez en pantalla):
 *
 *  normal      Sin comparar y con movimiento. Cada toque del cursor es un `pointerenter`
 *              no confiable sobre un punto REAL del gráfico, con su globo lleno; el gráfico
 *              queda idéntico (outerHTML) tras soltar el punto; el globo que abre es el que
 *              abre el mismo evento hecho a mano.
 *              También: el carrusel de tipos de fuente muestra otro tipo y vuelve; la franja
 *              se desliza de lado y vuelve; las frases junto al cursor.
 *  persona     Un gráfico que pasa bajo el mouse quieto al hacer scroll (300 ms) no lo
 *              detiene; quedarse 1 s sobre una franja detiene las tres franjas (el tipo
 *              queda aprendido) y nada más; mover el mouse sobre las barras o hacer clic
 *              en la araña los corta al instante; al repintar la ficha lo aprendido no
 *              vuelve; el carrusel solo se corta con su flecha.
 *  uso         Usar el zoom o la pista de una franja (`cg-franja-uso`) a mitad del vaivén
 *              apaga las franjas y deja la tocada donde la persona la dejó.
 *  reducido    Con prefers-reduced-motion no corre nada.
 *  comparacion Con `?vs=` no corre nada.
 *  memoria     Lo aprendido se recuerda 24 horas: con marcas recientes no corre ningún
 *              tutorial, con marcas de 25 horas corren los siete y usar una franja renueva
 *              solo su marca; sin marcas queda escrita con su instante; las marcas inválidas
 *              o vencidas se ignoran y se limpian; con un almacenamiento que lanza (al leer
 *              o al escribir) todo sigue por visita. Cada documento parte con el
 *              almacenamiento vacío salvo lo que la situación prepara.
 *  navegacion  Pasa de sin comparar a comparar (se detiene), vuelve (retoma) y se va a la
 *              lista de rubros (no queda nada vivo: ni temporizadores ni cuadros ni cursores).
 *  relevo      Un solo tutorial a la vez (en «normal» se cuentan los cursores y las frases
 *              que se ven juntos). El que tiene el turno lo suelta y otro sigue: al salir
 *              de pantalla (con la ventana baja, se lleva a la vista el gráfico más lejano)
 *              y al quedarse sin puntos (el carrusel con un tipo elegido a mitad de su
 *              vuelta). Al apagarse en uso se mide en «uso».
 *  pulso       Con barras y carrusel ya aprendidos, la araña toma el turno y, tras su primer
 *              toque, su caja empieza a lanzar al consultarla (una falla a mitad de vuelta: se
 *              queda con el turno sin dar pulso). Una franja debe tomar el turno en < 20 s y
 *              el cursor trabado debe ocultarse. La falla inyectada lleva una marca y no
 *              cuenta en `errores`.
 *  scroll      La página se mueve ±4 px cada 30 ms durante 12 s: cada toque ocurre con el
 *              cursor opaco. En «relevo», el dueño que sale de pantalla se oculta aunque la
 *              página siga moviéndose (sin cursor fantasma).
 *
 * Los temporizadores y cuadros de animación que crea tutorial.js se cuentan por su pila de
 * llamadas, no por la contabilidad del módulo. Imprime JSON por stdout; asevera pytest.
 */
import { mkdtempSync, rmSync, mkdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const [url, chrome, marca, vs] = process.argv.slice(2, 6);
const FALLA_INYECTADA = "falla-inyectada-del-pulso";
const iCap = process.argv.indexOf("--capturas");
const dirCapturas = iCap > 0 ? process.argv[iCap + 1] : null;
if (dirCapturas) mkdirSync(dirCapturas, { recursive: true });

const perfil = perfilTemporal("tutorial-panel");
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=1280,900", "--remote-debugging-port=0",
  `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost",
  "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] });

const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

/* Antes de que corra nada de la página. */
const ESPIA = `(() => {
  /* Lo que tutorial.js tiene vivo: se cuenta por quién llamó, no por lo que el módulo dice. */
  const vivos = new Set();
  const mio = () => new Error().stack.includes("/static/tutorial.js");
  const st = window.setTimeout, ct = window.clearTimeout, ra = window.requestAnimationFrame, ca = window.cancelAnimationFrame;
  window.setTimeout = function (f, ms, ...a) {
    if (typeof f !== "function" || !mio()) return st.call(window, f, ms, ...a);
    const id = st.call(window, function () { vivos.delete("t" + id); return f.apply(this, arguments); }, ms, ...a);
    vivos.add("t" + id); return id;
  };
  window.clearTimeout = function (id) { vivos.delete("t" + id); return ct.call(window, id); };
  window.requestAnimationFrame = function (f) {
    if (!mio()) return ra.call(window, f);
    const id = ra.call(window, function (t) { vivos.delete("r" + id); return f.call(this, t); });
    vivos.add("r" + id); return id;
  };
  window.cancelAnimationFrame = function (id) { vivos.delete("r" + id); return ca.call(window, id); };
  window.__vivosTuto = () => vivos.size;

  /* Lo que se ve sin pasar por eventos: las frases junto al cursor, el nombre del tipo en el
   * carrusel y el scroll de la primera franja, muestreados cada 40 ms. */
  window.__frases = [];
  window.__carrusel = [];
  window.__pista0 = [];
  /* Cuántos cursores (opacidad > 0,5) y frases se vieron a la vez, como máximo. */
  window.__juntos = { cursores: 0, frases: 0 };
  /* Qué gráfico tiene el cursor a la vista (opacidad > 0,5), cada vez que cambia: «tipo:índice». */
  window.__duenos = [];
  /* Cuándo la primera franja empieza su vaivén y dónde estaba su pista en ese momento. */
  window.__vaiven0 = null;
  const GRAFICOS = { arana: ".arana-caja", franja: ".franja-caja", barras: ".sups-caja", carrusel: ".cg-fuentes-din" };
  const sobre = (k) => {
    const b = k.getBoundingClientRect();
    for (const [tipo, sel] of Object.entries(GRAFICOS)) {
      const cs = [...document.querySelectorAll(sel)];
      const i = cs.findIndex((c) => { const r = c.getBoundingClientRect(); return b.left >= r.left - 4 && b.left <= r.right + 4 && b.top >= r.top - 4 && b.top <= r.bottom + 4; });
      if (i >= 0) return tipo + ":" + i;
    }
    return "fuera";
  };
  const muestrear = () => {
    const vistos = [...document.querySelectorAll(".tuto-cursor")].filter((c) => Number(c.style.opacity) > 0.5)
      .sort((a, b) => Number(b.style.opacity) - Number(a.style.opacity));
    if (vistos.length) {
      const quien = sobre(vistos[0]), ult = window.__duenos[window.__duenos.length - 1];
      if (!ult || ult.quien !== quien) window.__duenos.push({ quien, t: performance.now() });
    }
    if (!window.__vaiven0) for (const k of document.querySelectorAll(".tuto-cursor")) {
      const t = k.querySelector(".tuto-txt");
      if (t && t.style.display !== "none" && t.textContent === "Desliza de lado" && sobre(k) === "franja:0") {
        window.__vaiven0 = { t: performance.now(), sl: Math.round(document.querySelector(".franja-caja .franja-pista").scrollLeft) };
      }
    }
    const cur = vistos.length;
    const fra = [...document.querySelectorAll(".tuto-txt")].filter((t) => t.style.display !== "none" && t.textContent).length;
    window.__juntos.cursores = Math.max(window.__juntos.cursores, cur);
    window.__juntos.frases = Math.max(window.__juntos.frases, fra);
    for (const t of document.querySelectorAll(".tuto-txt")) {
      if (t.style.display !== "none" && t.textContent && !window.__frases.includes(t.textContent)) window.__frases.push(t.textContent);
    }
    const nom = document.querySelector(".cg-fuentes-din > .f-sub > .cg-carrusel .cg-car-nom");
    const txt = nom ? nom.textContent : null;
    if (txt && window.__carrusel[window.__carrusel.length - 1] !== txt) window.__carrusel.push(txt);
    const p0 = document.querySelector(".franja-caja .franja-pista");
    if (p0) window.__pista0.push(Math.round(p0.scrollLeft));
    st.call(window, muestrear, 40);
  };
  st.call(window, muestrear, 40);

  const TIPOS = { "arana-caja": "arana", "franja-caja": "franja", "sups-caja": "barras" };
  /* El globo de las barras cuelga del bloque «Por plataforma», fuera de la caja de las filas. */
  const globoDe = (c) => c.querySelector(".franja-globo") || ((c.closest(".sups") || c).querySelector(":scope > .franja-globo"));
  const tipoDe = (n) => { const c = n.closest && n.closest(".arana-caja, .franja-caja, .sups-caja"); return c ? [c, TIPOS[[...c.classList].find((k) => TIPOS[k])]] : [null, null]; };
  window.__toques = [];   // lo que el tutorial toca
  window.__reales = [];   // lo que la persona toca (eventos de confianza)
  window.__quietos = 0;   // pointermove de confianza sin desplazamiento
  document.addEventListener("pointermove", (e) => { if (e.isTrusted && !e.movementX && !e.movementY) window.__quietos++; }, true);
  window.__objetivos = [];
  window.__manual = false;
  const antes = new Map();   // caja → su HTML antes de tocar
  const ultimo = new Map();  // caja → su último toque
  const dentro = (r, x, y) => x >= r.left - 4 && x <= r.right + 4 && y >= r.top - 4 && y <= r.bottom + 4;
  document.addEventListener("pointerenter", (e) => {
    if (window.__manual) return;
    const [c, tipo] = tipoDe(e.target);
    if (!c) return;
    if (e.isTrusted) { window.__reales.push({ tipo }); return; }
    antes.set(c, c.outerHTML);
    const r = c.getBoundingClientRect();
    const sobreLaCaja = [...document.querySelectorAll(".tuto-cursor")].filter((k) => { const b = k.getBoundingClientRect(); return dentro(r, b.left, b.top); });
    const hay = sobreLaCaja.length > 0;
    /* La opacidad del cursor que toca (el más visible sobre la caja). */
    const opac = Math.max(0, ...sobreLaCaja.map((k) => Number(k.style.opacity) || 0));
    const idx = [...document.querySelectorAll("." + [...c.classList].find((k) => TIPOS[k]))].indexOf(c);
    const obj = [...c.querySelectorAll("*")].indexOf(e.target);
    const toque = { tipo, idx, obj, trusted: e.isTrusted, cursorDentro: hay, opac, destino: e.target.getAttribute("class") || e.target.tagName,
      t: performance.now(), globo: null, igual: null, i: window.__objetivos.length };
    window.__objetivos.push(e.target);
    window.__toques.push(toque);
    ultimo.set(c, toque);
    queueMicrotask(() => {
      const g = globoDe(c);
      toque.globo = g ? { oculto: g.hidden, texto: g.textContent, filas: g.querySelectorAll(".fg-fila").length } : null;
    });
  }, true);
  document.addEventListener("pointerleave", (e) => {
    if (window.__manual || e.isTrusted) return;
    const [c] = tipoDe(e.target);
    if (!c || !antes.has(c)) return;
    const html = antes.get(c), toque = ultimo.get(c);
    /* Tras la microtarea: cuando tutorial.js ya terminó de soltar el punto. */
    queueMicrotask(() => { toque.igual = c.outerHTML === html; if (!toque.igual) toque.dif = { antes: html.length, despues: c.outerHTML.length }; });
  }, true);
  window.__repetir = (i) => {
    window.__manual = true;
    try {
      const n = window.__objetivos[i], [c] = tipoDe(n);
      n.dispatchEvent(new PointerEvent("pointerenter", { bubbles: false }));
      const g = globoDe(c);
      const out = g ? { oculto: g.hidden, texto: g.textContent } : null;
      n.dispatchEvent(new PointerEvent("pointerleave", { bubbles: false }));
      return out;
    } finally { window.__manual = false; }
  };
})();`;

/* Solo en «normal»: aleja cada franja a ×1 apenas mide su pista, antes de que arranque el
 * tutorial. Con el zoom de partida (×2,4 en la tarjeta de 322 px) la ficha de Banca no tiene
 * ningún vecino de la marca a la vista y el tutorial no abre globos en la franja. */
const ALEJAR = `(() => {
  const st = window.setTimeout;
  const hechas = new WeakSet();
  const mirar = () => {
    for (const c of document.querySelectorAll(".franja-caja")) {
      const p = c.querySelector(".franja-pista");
      if (hechas.has(c) || !c._demo || !p || p.scrollWidth <= p.clientWidth + 2) continue;
      hechas.add(c); c._demo.zoom(0.01);
    }
    st.call(window, mirar, 15);
  };
  st.call(window, mirar, 15);
})();`;

/* Quieta: nada que se mueva hacia su valor (las repeticiones sin fin no cuentan). */
const QUIETA = `!document.documentElement.dataset.moviendo
  && document.getAnimations().filter((a) => !(a.effect && a.effect.getTiming && a.effect.getTiming().iterations === Infinity)).length === 0
  && (typeof MOVIENDO === "undefined" || MOVIENDO.size === 0)`;

async function main() {
  const p = await esperarPuerto(perfil, proc);
  const info = await (await fetch(`http://127.0.0.1:${p}/json/list`)).json();
  const blanco = info.find((t) => t.type === "page");
  const ws = new WebSocket(blanco.webSocketDebuggerUrl);
  await new Promise((ok, mal) => { ws.onopen = ok; ws.onerror = mal; });
  let n = 0;
  const pend = new Map();
  let cargada = false;
  const errores = [];
  const inyectadas = [];
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pend.has(msg.id)) { pend.get(msg.id)(msg); pend.delete(msg.id); }
    else if (msg.method === "Page.loadEventFired") cargada = true;
    else if (msg.method === "Runtime.exceptionThrown" && JSON.stringify(msg.params).includes(FALLA_INYECTADA)) inyectadas.push(1);
    else if (msg.method === "Runtime.exceptionThrown") errores.push(msg.params.exceptionDetails?.exception?.description || msg.params.exceptionDetails?.text);
    else if (msg.method === "Runtime.consoleAPICalled" && msg.params.type === "error") errores.push(msg.params.args.map((a) => a.value ?? a.description).join(" "));
  };
  const cdp = (method, params = {}) => new Promise((ok) => {
    const id = ++n; pend.set(id, ok);
    ws.send(JSON.stringify({ id, method, params }));
  });
  const evaluar = async (expr) => {
    const r = await cdp("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.result?.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails));
    return r.result?.result?.value ?? null;
  };
  await cdp("Page.enable");
  await cdp("Runtime.enable");
  await cdp("Page.addScriptToEvaluateOnNewDocument", { source: ESPIA });

  const esperar = async (expr, veces = 600) => {
    for (let i = 0; i < veces; i++) {
      if (await evaluar(expr)) return true;
      await dormir(50);
    }
    return false;
  };
  const LISTA = `(() => {
    const f = document.querySelector("#vista .ficha");
    if (!f || f.getAttribute("aria-busy")) return false;
    return !!f.querySelector(".arana-caja .arana-golpe") && !!f.querySelector(".franja-caja circle.hit") && !!f.querySelector(".sups-caja");
  })()`;
  const movimiento = (sin) => cdp("Emulation.setEmulatedMedia", { features: [
    { name: "prefers-reduced-motion", value: sin ? "reduce" : "no-preference" }] });
  const ventana = (w = 1280, h = 2600) => cdp("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 1, mobile: false });
  /* Cada documento parte con el almacenamiento vacío (el perfil de Chrome es uno solo y lo
   * aprendido se recuerda entre cargas): `prep` es JS que corre antes que la página, con
   * el que una situación deja marcas puestas o un almacenamiento que falla. */
  const abrir = async (hash, prep = "") => {
    cargada = false;
    await cdp("Page.navigate", { url: "about:blank" });
    for (let i = 0; i < 100 && !cargada; i++) await dormir(30);
    cargada = false;
    const limpio = await cdp("Page.addScriptToEvaluateOnNewDocument", {
      source: `(() => { try { window.localStorage.clear(); } catch (e) {} ${prep} })();` });
    await cdp("Page.navigate", { url: `${url}${hash}` });
    for (let i = 0; i < 200 && !cargada; i++) await dormir(50);
    await cdp("Page.removeScriptToEvaluateOnNewDocument", { identifier: limpio.result.identifier });
    await esperar(LISTA);
    await esperar(QUIETA, 150);
  };
  const H = { sin: `#/marca/${marca}`, vs: `#/marca/${marca}?vs=${encodeURIComponent(vs)}` };
  const estado = () => evaluar(`({ activos: window.tutorialCursor ? window.tutorialCursor.activos() : -1,
    vivos: window.__vivosTuto(), cursores: document.querySelectorAll(".tuto-cursor").length,
    toques: window.__toques.length, reales: window.__reales.length, cajas: {
      arana: !!document.querySelector(".arana-caja"), franja: !!document.querySelector(".franja-caja"), barras: !!document.querySelector(".sups-caja"),
      carrusel: !!document.querySelector(".fuentes-citadas .cg-fuentes-din > .f-sub > .cg-carrusel") } })`);
  const foto = async (nombre) => {
    if (!dirCapturas) return;
    const r = await cdp("Page.captureScreenshot", { format: "png" });
    writeFileSync(join(dirCapturas, nombre), Buffer.from(r.result.data, "base64"));
  };
  const centroDe = (sel) => evaluar(`(() => { const c = document.querySelector(${JSON.stringify(sel)}); c.scrollIntoView({ block: "center" });
    const r = c.getBoundingClientRect(); return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) }; })()`);
  const raton = (type, x, y, extra = {}) => cdp("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1, ...extra });
  const salida = { errores };

  /* ── normal ── */
  await movimiento(false); await ventana();
  const alejar = await cdp("Page.addScriptToEvaluateOnNewDocument", { source: ALEJAR });
  await abrir(H.sin);
  await cdp("Page.removeScriptToEvaluateOnNewDocument", { identifier: alejar.result.identifier });
  salida.normal = { inicio: await estado() };
  const t0 = Date.now();
  /* Hasta que haya dos puntos distintos de la araña y de las franjas, y cada grupo de barras
   * tocado haya terminado su vuelta (con un turno a la vez, una vuelta puede quedar a medias). */
  salida.normal.completo = await esperar(`(() => { const t = window.__toques;
    const dist = (f) => new Set(t.filter(f).map((x) => x.idx + ":" + x.obj)).size;
    const grupos = [...new Set(t.filter((x) => x.tipo === "barras").map((x) => x.idx))];
    return dist((x) => x.tipo === "arana") >= 2 && dist((x) => x.tipo === "franja") >= 2 && grupos.length >= 1
      && grupos.every((i) => dist((x) => x.tipo === "barras" && x.idx === i) >= 2); })()`, 2400);
  salida.normal.esperaMs = Date.now() - t0;
  /* Y que esos puntos ya se hayan soltado (el último globo sigue abierto ~2 s). */
  const kNormal = await evaluar(`window.__toques.length`);
  await esperar(`window.__toques.slice(0, ${kNormal}).every((t) => t.igual !== null)`, 200);
  salida.normal.toques = await evaluar(`window.__toques.slice(0, ${kNormal}).map((t) => ({ ...t }))`);
  if (dirCapturas) for (const tipo of ["arana", "franja", "barras"]) {
    const ya = await evaluar(`window.__toques.length`);
    await esperar(`window.__toques.slice(${ya}).some((x) => x.tipo === "${tipo}")`, 300);
    await dormir(400);
    await foto(`1-cursor-${tipo}.png`);
  }
  salida.normal.repeticiones = [];
  const k = salida.normal.toques.length;
  /* Deja de tocar (se pausa moviendo la ficha a comparar sería otra situación): lee la réplica a mano
   * sobre los mismos puntos, con el espía apagado. */
  for (let i = 0; i < k; i++) salida.normal.repeticiones.push(await evaluar(`window.__repetir(${i})`));
  salida.normal.conCursor = await evaluar(`document.querySelectorAll(".tuto-cursor").length`);
  salida.normal.capaOculta = await evaluar(`document.querySelector(".tuto-capa").getAttribute("aria-hidden")`);
  salida.normal.capaFuera = await evaluar(`!document.querySelector("#vista .tuto-cursor, #vista .tuto-capa, .ficha .tuto-cursor")`);
  /* El vaivén de la primera franja y el carrusel: se espera a que terminen su vuelta. */
  /* El vaivén de la primera franja se espera por su pista (que se movió), no por la frase:
   * con varias franjas a la vista, la frase puede ser de otra. */
  await esperar(`window.__carrusel.length >= 3 && (() => { const v = window.__pista0; return v.length > 0 && Math.max(...v) - Math.min(...v) > 15; })()`, 1600);
  await dormir(3000);
  salida.normal.juntos = await evaluar(`({ ...window.__juntos })`);
  /* Quién tuvo el cursor a la vista, en orden (sin los tramos fuera de un gráfico). */
  salida.normal.orden = await evaluar(`window.__duenos.map((d) => d.quien).filter((q) => q !== "fuera")
    .filter((q, i, a) => i === 0 || a[i - 1] !== q)`);
  salida.normal.frases = await evaluar(`window.__frases.slice()`);
  salida.normal.carrusel = await evaluar(`window.__carrusel.slice()`);
  salida.normal.pista0 = await evaluar(`(() => { const v = window.__pista0; return { min: Math.min(...v), max: Math.max(...v),
    ultimo: v[v.length - 1], centrada: (() => { const c = document.querySelector(".franja-caja"); const p = c.querySelector(".franja-pista");
      const yo = c.querySelector("circle.yo"); if (!yo) return null; const r = p.getBoundingClientRect(), y = yo.getBoundingClientRect();
      return Math.round(Math.abs(y.left + y.width / 2 - (r.left + r.width / 2))); })() }; })()`);

  /* ── persona ── */
  await abrir(H.sin);
  await esperar(`window.__toques.length >= 1`, 400);
  salida.persona = { antes: await estado() };
  /* Ventana baja, para que haya scroll: el mouse se aparca arriba de la página y el gráfico
   * se trae bajo él con scroll, sin mover el mouse (así cada corte se prueba por separado). */
  await ventana(1280, 900);
  await dormir(200);
  const enPagina = (sel) => evaluar(`(() => { const r = document.querySelector(${JSON.stringify(sel)}).getBoundingClientRect();
    return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + window.scrollY + r.height / 2) }; })()`);
  const aparcar = async (x) => { await evaluar(`window.scrollTo(0, 0)`); await dormir(150); await raton("mouseMoved", x, 450); await dormir(150); };
  const traer = (q) => evaluar(`window.scrollTo(0, ${q.y} - 450)`);
  /* Pasar de largo: la franja pasa 300 ms bajo el mouse quieto y se va. */
  const qFr = await enPagina(".franja-caja");
  await aparcar(qFr.x);
  salida.persona.aparcado = await estado();
  await traer(qFr); await dormir(150);
  /* Un pointermove sin desplazamiento (el que algunos navegadores emiten al hacer scroll) no cuenta. */
  await raton("mouseMoved", qFr.x, 450); await dormir(150);
  await evaluar(`window.scrollTo(0, 0)`); await dormir(900);
  salida.persona.pasoDeLargo = await estado();
  salida.persona.realesDeLargo = await evaluar(`window.__reales.map((r) => r.tipo)`);
  salida.persona.quietos = await evaluar(`window.__quietos`);
  /* Quedarse: la franja bajo el mouse quieto, un segundo. */
  const tFr = await evaluar(`window.__toques.filter((x) => x.tipo === "franja").length`);
  await traer(qFr); await dormir(1000);
  salida.persona.quedoQuieto = await estado();
  /* Mover el mouse sobre las barras: se corta al instante (antes del medio segundo). */
  const qBa = await enPagina(".sups-caja");
  await aparcar(qBa.x);
  await traer(qBa); await dormir(100);
  await raton("mouseMoved", qBa.x + 24, 450); await dormir(100);
  salida.persona.trasMover = await estado();
  /* Un clic en la araña sin mover el mouse: también al instante. */
  const qAr = await enPagina(".arana-caja");
  await aparcar(qAr.x);
  await traer(qAr); await dormir(100);
  await raton("mousePressed", qAr.x, 450); await raton("mouseReleased", qAr.x, 450); await dormir(100);
  salida.persona.trasClic = await estado();
  await aparcar(4);
  await dormir(6000);
  salida.persona.franjasDespues = await evaluar(`window.__toques.filter((x) => x.tipo === "franja").length`) - tFr;
  /* La ficha se vuelve a pintar (comparar y volver) en la misma visita: lo aprendido no vuelve. */
  await evaluar(`location.hash = ${JSON.stringify(H.vs)}`);
  await esperar(`!!document.querySelector("#vista .ficha.comparando") && !document.querySelector("#vista .ficha[aria-busy]")`);
  await evaluar(`location.hash = ${JSON.stringify(H.sin)}`);
  await esperar(`!document.querySelector("#vista .ficha.comparando") && !!document.querySelector("#vista .ficha .franja-caja circle.hit") && !document.querySelector("#vista .ficha[aria-busy]")`);
  await dormir(1500);
  salida.persona.repintada = await estado();
  /* El carrusel: pasar y mover el mouse sobre la barra de tipos no lo corta; su flecha sí. */
  const qCa = await enPagina(".cg-fuentes-din > .f-sub > .apilada");
  await aparcar(qCa.x);
  await traer(qCa); await dormir(100);
  await raton("mouseMoved", qCa.x + 30, 450); await raton("mouseMoved", qCa.x - 30, 450); await dormir(900);
  salida.persona.carruselPasado = await estado();
  const qFl = await centroDe(".cg-fuentes-din > .f-sub > .cg-carrusel .cg-car-flecha");
  await raton("mouseMoved", qFl.x, qFl.y); await raton("mousePressed", qFl.x, qFl.y); await raton("mouseReleased", qFl.x, qFl.y);
  await dormir(150);
  salida.persona.trasFlecha = await estado();
  await raton("mouseMoved", 4, 4);
  await ventana();

  /* JS que deja marcas de lo aprendido antes de que corra la página. */
  const marcas = (o) => `try { window.localStorage.setItem("tutorial.aprendidos", JSON.stringify(${o})); } catch (e) {}`;

  /* ── uso ── barras y carrusel ya aprendidos: quedan la araña y las tres franjas */
  await abrir(H.sin, marcas(`{ barras: Date.now(), carrusel: Date.now() }`));
  /* A mitad del vaivén de la primera franja (su pista ya se movió desde donde partió). */
  /* Si la primera franja nunca llega a su vaivén, se anota (`enVaiven` falso) sin caerse. */
  await esperar(`!!window.__vaiven0`, 1600);
  const sl0 = await evaluar(`window.__vaiven0 ? window.__vaiven0.sl : Math.round(document.querySelector(".franja-caja .franja-pista").scrollLeft)`);
  const enVaiven = await esperar(`Math.abs(document.querySelector(".franja-caja .franja-pista").scrollLeft - ${sl0}) > 15`, 300);
  salida.uso = { enVaiven, antes: await estado() };
  /* Con el zoom de partida: lo que toca en la franja está a la vista en la pista. */
  salida.uso.toquesFranja = await evaluar(`window.__toques.filter((x) => x.tipo === "franja").map((x) => x.cursorDentro)`);
  salida.uso.alUsar = await evaluar(`(() => { window.__tUso = performance.now(); const c = document.querySelector(".franja-caja"); const p = c.querySelector(".franja-pista");
    document.dispatchEvent(new CustomEvent("cg-franja-uso", { detail: c })); return Math.round(p.scrollLeft); })()`);
  await dormir(500);
  salida.uso.despues = await estado();
  salida.uso.dejada = await evaluar(`Math.round(document.querySelector(".franja-caja .franja-pista").scrollLeft)`);
  salida.uso.partida = sl0;
  const tUso = salida.uso.despues.toques;
  await dormir(6000);
  salida.uso.franjasDespues = await evaluar(`window.__toques.slice(${tUso}).filter((x) => x.tipo === "franja").length`);
  /* La franja tenía el turno al apagarse: lo soltó y otro gráfico siguió. */
  salida.uso.otro = await esperar(`window.__duenos.some((d) => d.t > window.__tUso && !d.quien.startsWith("franja"))`, 240);
  /* Desde que se apagó hasta que otro tuvo el cursor a la vista. */
  salida.uso.ms = await evaluar(`(() => { const d = window.__duenos.find((d) => d.t > window.__tUso && !d.quien.startsWith("franja"));
    return d ? Math.round(d.t - window.__tUso) : null; })()`);

  /* ── reducido ── */
  await movimiento(true);
  await abrir(H.sin);
  await dormir(7000);
  salida.reducido = await estado();
  await movimiento(false);

  /* ── comparacion ── */
  await abrir(H.vs);
  await dormir(7000);
  salida.comparacion = await estado();
  salida.comparacion.clase = await evaluar(`document.querySelector("#vista .ficha").className`);

  /* ── memoria ── lo aprendido se recuerda 24 horas en localStorage */
  const HORA = 3600 * 1000;
  const guardado = () => evaluar(`(() => { try { const t = window.localStorage.getItem("tutorial.aprendidos"); return t === null ? null : JSON.parse(t); } catch (e) { return "error"; } })()`);
  const usarFranja = () => evaluar(`(() => { const antes = Date.now();
    document.dispatchEvent(new CustomEvent("cg-franja-uso", { detail: document.querySelector(".franja-caja") }));
    return { antes, despues: Date.now() }; })()`);
  const T4 = (ms) => `{ arana: Date.now() - ${ms}, franja: Date.now() - ${ms}, barras: Date.now() - ${ms}, carrusel: Date.now() - ${ms} }`;
  salida.memoria = {};
  /* (a) Marcas de hace una hora: no corre ningún tutorial. */
  await abrir(H.sin, marcas(T4(HORA)));
  await dormir(3000);
  salida.memoria.reciente = await estado();
  /* (b) Marcas de hace 25 horas: corren los siete; al usar una franja se renueva solo esa marca
   *     y lo vencido se limpia. */
  await abrir(H.sin, marcas(T4(25 * HORA)));
  salida.memoria.vencida = { antes: await estado() };
  salida.memoria.vencida.instantes = await usarFranja();
  await dormir(300);
  salida.memoria.vencida.despues = await estado();
  salida.memoria.vencida.guardado = await guardado();
  /* (c) Sin marcas: al usar una franja queda escrita con su instante, y solo ella. */
  await abrir(H.sin);
  salida.memoria.escritura = { antes: await guardado() };
  salida.memoria.escritura.instantes = await usarFranja();
  salida.memoria.escritura.guardado = await guardado();
  /* (e) Mezcla: araña reciente, franja inválida, barras vencidas: corren 3 franjas, 2 barras y
   *     el carrusel; al aprender se limpian la inválida y la vencida. */
  await abrir(H.sin, marcas(`{ arana: Date.now() - ${HORA}, franja: "basura", barras: Date.now() - ${25 * HORA} }`));
  salida.memoria.mixta = { antes: await estado() };
  await usarFranja();
  await dormir(300);
  salida.memoria.mixta.guardado = await guardado();
  /* (f) Una marca de hace 20 horas (vigente) se renueva al volver a usar ese tipo. */
  await abrir(H.sin, marcas(`{ franja: Date.now() - ${20 * HORA} }`));
  salida.memoria.renovada = { antes: await estado(), previa: await guardado() };
  salida.memoria.renovada.instantes = await usarFranja();
  salida.memoria.renovada.guardado = await guardado();
  /* (d) Almacenamiento que lanza al leer o al escribir: se comporta como antes (por visita). */
  const CASOS_LS = {
    bloqueado: `window.__lsIntentos = 0; Object.defineProperty(window, "localStorage", { configurable: true,
      get() { window.__lsIntentos++; throw new DOMException("bloqueado", "SecurityError"); } });`,
    metodos: `window.__lsIntentos = 0; for (const m of ["getItem", "setItem"]) Storage.prototype[m] = function () {
      window.__lsIntentos++; throw new DOMException("sin cupo", "QuotaExceededError"); };`,
  };
  for (const [caso, prep] of Object.entries(CASOS_LS)) {
    await abrir(H.sin, prep);
    salida.memoria[caso] = { antes: await estado() };
    await usarFranja();
    await dormir(300);
    salida.memoria[caso].despues = await estado();
    salida.memoria[caso].intentos = await evaluar(`window.__lsIntentos`);
    await evaluar(`location.hash = ${JSON.stringify(H.vs)}`);
    await esperar(`!!document.querySelector("#vista .ficha.comparando") && !document.querySelector("#vista .ficha[aria-busy]")`);
    await evaluar(`location.hash = ${JSON.stringify(H.sin)}`);
    await esperar(`!document.querySelector("#vista .ficha.comparando") && !!document.querySelector("#vista .ficha .franja-caja circle.hit") && !document.querySelector("#vista .ficha[aria-busy]")`);
    await dormir(800);
    salida.memoria[caso].repintada = await estado();
  }

  /* ── relevo ── al salir de pantalla, el que tiene el turno lo suelta */
  salida.relevo = {};
  await abrir(H.sin);
  await esperar(`window.__duenos.some((d) => d.quien !== "fuera")`, 600);
  /* El dueño es el que tiene el cursor a la vista AHORA (el primero ya pudo terminar su vuelta). */
  await esperar(`(() => { const d = window.__duenos; return d.length && d[d.length - 1].quien !== "fuera"; })()`, 600);
  const dueno = await evaluar(`(() => { const d = window.__duenos[window.__duenos.length - 1]; return d && d.quien !== "fuera" ? d.quien : null; })()`);
  if (!dueno) salida.relevo.dueno = null;
  else {
  /* Desde aquí: el relevo puede llegar apenas el dueño sale de pantalla. */
  await evaluar(`window.__tRel = performance.now()`);
  const SEL = `{ arana: ".arana-caja", franja: ".franja-caja", barras: ".sups-caja", carrusel: ".cg-fuentes-din > .f-sub > .apilada" }`;
  const cuadros = () => evaluar(`new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)))`);
  const fuera = (q) => evaluar(`(() => { const SEL = ${SEL}; const [tipo, i] = ${JSON.stringify(q)}.split(":");
    const r = document.querySelectorAll(SEL[tipo])[Number(i)].getBoundingClientRect();
    return r.bottom < 0 || r.top > window.innerHeight; })()`);
  /* El gráfico más lejano (en vertical) del que tiene el turno. */
  salida.relevo.lejos = await evaluar(`(() => {
    const SEL = ${SEL};
    const caja = (q) => { const [tipo, i] = q.split(":"); return document.querySelectorAll(SEL[tipo])[Number(i)]; };
    const y = (c) => { const r = c.getBoundingClientRect(); return r.top + window.scrollY + r.height / 2; };
    const yd = y(caja(${JSON.stringify(dueno)}));
    let mejor = null;
    for (const [tipo, sel] of Object.entries(SEL)) document.querySelectorAll(sel).forEach((c, i) => {
      const dist = Math.abs(y(c) - yd);
      if (!mejor || dist > mejor.dist) mejor = { quien: tipo + ":" + i, dist: Math.round(dist) };
    });
    return mejor; })()`);
  const objetivo = salida.relevo.lejos.quien;
  /* La página se mueve ±4 px cada 30 ms desde antes de que el dueño salga de pantalla hasta
   * 1,2 s después de traer el objetivo: el dueño se oculta con la página en movimiento. */
  await evaluar(`(() => { let s = 4; window.__vaiven = setInterval(() => { window.scrollBy(0, s); s = -s; }, 30); })()`);
  /* Ventana baja con el objetivo fuera de pantalla (y visto fuera: el carrusel corre una vez
   * cada vez que ENTRA en pantalla), y recién entonces se lo trae a la vista. */
  await ventana(1280, 600);
  const extremo = await evaluar(`(() => { const SEL = ${SEL}; const [tipo, i] = ${JSON.stringify(objetivo)}.split(":");
    const r = document.querySelectorAll(SEL[tipo])[Number(i)].getBoundingClientRect();
    const y = r.top + window.scrollY + r.height / 2; return y > document.documentElement.scrollHeight / 2 ? 0 : document.documentElement.scrollHeight; })()`);
  await evaluar(`window.scrollTo(0, ${extremo})`);
  await cuadros(); await dormir(300); await cuadros();
  salida.relevo.objetivoFueraAntes = await fuera(objetivo);
  await evaluar(`(() => { const SEL = ${SEL}; const [tipo, i] = ${JSON.stringify(objetivo)}.split(":");
    const r = document.querySelectorAll(SEL[tipo])[Number(i)].getBoundingClientRect();
    window.scrollTo(0, r.top + window.scrollY + r.height / 2 - 300); })()`);
  await dormir(1200);
  await evaluar(`clearInterval(window.__vaiven)`);
  salida.relevo.fantasmas = await evaluar(`[...document.querySelectorAll(".tuto-cursor")].filter((c) => {
    const b = c.getBoundingClientRect(); return Number(c.style.opacity) > 0.05 && (b.top < 0 || b.top > window.innerHeight); }).length`);
  salida.relevo.dueno = dueno;
  salida.relevo.duenoFuera = await fuera(dueno);
  /* El relevo lo toma el objetivo: a la vista solo está él. */
  salida.relevo.otro = await esperar(`window.__duenos.some((d) => d.t > window.__tRel && d.quien === ${JSON.stringify(objetivo)})`, 600);
  salida.relevo.ms = await evaluar(`(() => { const d = window.__duenos.find((d) => d.t > window.__tRel && d.quien === ${JSON.stringify(objetivo)});
    return d ? Math.round(d.t - window.__tRel) : null; })()`);
  salida.relevo.duenos = await evaluar(`window.__duenos.map((d) => d.quien + "@" + Math.round(d.t - window.__tRel))`);
  }
  await ventana();

  /* ── relevo sin puntos ── el carrusel elige un tipo a mitad de su vuelta y suelta el turno.
   * Araña y barras ya aprendidas: quedan las tres franjas y el carrusel. */
  await abrir(H.sin, marcas(`{ arana: Date.now(), barras: Date.now() }`));
  salida.relevo.vacio = { antes: await estado() };
  /* El carrusel muestra otro tipo: empezó su vuelta y tiene el turno. */
  salida.relevo.vacio.enTurno = await esperar(`window.__carrusel.length >= 2`, 1200);
  /* Elegir un tipo con un clic que no es de la persona: filtra sin apagar el tutorial. */
  salida.relevo.vacio.filtra = await evaluar(`(() => { window.__tVac = performance.now();
    document.querySelector(".cg-fuentes-din > .f-sub > .apilada > i[data-tipo]").click();
    return document.querySelector(".cg-fuentes-din > .f-sub > .apilada").classList.contains("filtrando"); })()`);
  salida.relevo.vacio.otro = await esperar(`window.__duenos.some((d) => d.t > window.__tVac && d.quien.startsWith("franja"))`, 300);
  salida.relevo.vacio.ms = await evaluar(`(() => { const d = window.__duenos.find((d) => d.t > window.__tVac && d.quien.startsWith("franja"));
    return d ? Math.round(d.t - window.__tVac) : null; })()`);
  salida.relevo.vacio.duenos = await evaluar(`window.__duenos.map((d) => d.quien)`);

  /* ── pulso ── un dueño trabado no deja el tutorial quieto */
  salida.pulso = {};
  await abrir(H.sin, marcas(`{ barras: Date.now(), carrusel: Date.now() }`));
  salida.pulso.arana = await esperar(`window.__toques.some((t) => t.tipo === "arana")`, 1200);
  /* Tras su primer toque (a mitad de vuelta), la caja de la araña lanza al consultarla. */
  await evaluar(`(() => { const c = document.querySelector(".arana-caja");
    c.querySelector = c.querySelectorAll = () => { throw new Error(${JSON.stringify(FALLA_INYECTADA)}); };
    window.__tTraba = performance.now(); })()`);
  const t3 = Date.now();
  salida.pulso.otro = await esperar(`window.__duenos.some((d) => d.t > window.__tTraba + 1500 && d.quien.startsWith("franja"))`, 500);
  salida.pulso.ms = Date.now() - t3;
  await dormir(600);
  salida.pulso.inyectadas = inyectadas.length;
  salida.pulso.cursoresVisibles = await evaluar(`[...document.querySelectorAll(".tuto-cursor")].filter((c) => Number(c.style.opacity) > 0.05).length`);

  /* ── scroll ── la página se mueve mientras los tutoriales se pasan el turno */
  await ventana(1280, 1400);
  await abrir(H.sin);
  salida.scroll = {};
  await esperar(`window.__toques.length >= 1`, 600);
  const tScroll = await evaluar(`window.__toques.length`);
  await evaluar(`(() => { window.scrollTo(0, 200); let s = 4; window.__vaiven = setInterval(() => { window.scrollBy(0, s); s = -s; }, 30); })()`);
  await dormir(12000);
  await evaluar(`clearInterval(window.__vaiven)`);
  salida.scroll.toques = await evaluar(`window.__toques.slice(${tScroll}).map((t) => ({ tipo: t.tipo, opac: t.opac }))`);
  await ventana();

  /* ── navegacion ── */
  await abrir(H.sin);
  await esperar(`window.__toques.length >= 1`, 400);
  salida.navegacion = { corriendo: await estado() };
  /* La comparación llega sin repintar el gráfico: la ficha pasa a «comparando» y la vista cambia
   * en otra parte. El tutorial en marcha tiene que detenerse igual. */
  await evaluar(`document.querySelector("#vista .ficha").classList.add("comparando");
    document.querySelector("#vista").append(document.createElement("i"))`);
  await dormir(300);
  salida.navegacion.claseSola = await estado();
  await evaluar(`document.querySelector("#vista .ficha").classList.remove("comparando");
    document.querySelector("#vista > i").remove()`);
  await dormir(600);
  await evaluar(`location.hash = ${JSON.stringify(H.vs)}`);
  await esperar(`!!document.querySelector("#vista .ficha.comparando") && !document.querySelector("#vista .ficha[aria-busy]")`);
  await dormir(1500);
  salida.navegacion.comparando = await estado();
  const toquesC = salida.navegacion.comparando.toques;
  await dormir(5000);
  salida.navegacion.comparandoDespues = await estado();
  salida.navegacion.toquesComparando = salida.navegacion.comparandoDespues.toques - toquesC;
  await evaluar(`location.hash = ${JSON.stringify(H.sin)}`);
  await esperar(`!document.querySelector("#vista .ficha.comparando") && !!document.querySelector("#vista .ficha .franja-caja circle.hit") && !document.querySelector("#vista .ficha[aria-busy]")`);
  const toquesV = (await estado()).toques;
  await esperar(`window.__toques.length > ${toquesV}`, 400);
  salida.navegacion.vuelve = await estado();
  salida.navegacion.vuelveToques = salida.navegacion.vuelve.toques - toquesV;
  await evaluar(`document.getElementById("sia-logo").click()`);
  await esperar(`!document.querySelector("#vista .ficha")`);
  await dormir(120);
  salida.navegacion.enLaListaYa = await estado();
  await dormir(1400);
  salida.navegacion.enLaLista = await estado();
  salida.navegacion.sinFicha = await evaluar(`!document.querySelector("#vista .ficha")`);
  await dormir(5000);
  salida.navegacion.enLaListaDespues = await estado();

  salida.errores = errores;
  ws.close();
  process.stdout.write(JSON.stringify(salida));
}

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
