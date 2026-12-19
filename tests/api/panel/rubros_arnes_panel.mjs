/* La página de rubros, el desglose y la ficha rediseñada, MIRADOS en Chrome.
 *
 * Chrome headless por CDP, sin paquetes de npm. Recorre la pantalla como una
 * persona (clics de verdad con `Input.dispatchMouseEvent`, Enter de verdad con
 * `Input.dispatchKeyEvent`) y devuelve por stdout un JSON con lo que se vio.
 * Quien asevera es `test_rubros_pintados.py`.
 *
 *   node rubros_arnes_panel.mjs <url-del-panel> <chrome> [--capturas <dir>]
 */
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const [url, chrome] = process.argv.slice(2, 4);
const iCap = process.argv.indexOf("--capturas");
const dirCapturas = iCap > 0 ? process.argv[iCap + 1] : null;

const perfil = perfilTemporal("rubros-panel");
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
  const errores = [];
  ws.addEventListener("message", (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); }
    if (m.method === "Runtime.exceptionThrown") errores.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
  });
  const cdp = (method, params = {}) => new Promise((ok) => { const id = ++n; pend.set(id, ok); ws.send(JSON.stringify({ id, method, params })); });
  const evaluar = async (expr) => {
    const r = await cdp("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.result?.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails).slice(0, 2000));
    return r.result.result.value;
  };
  /* Espera una condición OBSERVABLE y, si no llega, falla diciendo cuál. Antes
   * devolvía `false` y NINGÚN llamador lo miraba: con el runner lento el arnés
   * seguía de largo y medía una pantalla a medias, y pytest reportaba un
   * defecto del panel que era de la espera. */
  const esperar = async (expr, ms = 120000) => {
    const fin = Date.now() + ms;
    while (Date.now() < fin) { if (await evaluar(`!!(${expr})`)) return true; await dormir(80); }
    throw new Error(`la pantalla no llegó a «${expr.replace(/\s+/g, " ").slice(0, 160)}» en ${ms} ms`);
  };
  const ancho = async (w, esquema = "light", menos = false) => {
    await cdp("Emulation.setDeviceMetricsOverride", { width: w, height: 900, deviceScaleFactor: 1, mobile: w < 600 });
    await cdp("Emulation.setEmulatedMedia", { features: [
      { name: "prefers-color-scheme", value: esquema },
      { name: "prefers-reduced-motion", value: menos ? "reduce" : "no-preference" }] });
    await dormir(150);
  };
  /* Un clic de verdad en el centro del primer nodo que calza. */
  const clic = async (sel) => {
    const c = await evaluar(`(() => { const n = document.querySelector(${JSON.stringify(sel)});
      if (!n) return null; n.scrollIntoView({ block: "center" }); const r = n.getBoundingClientRect();
      return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()`);
    if (!c) throw new Error(`no hay ${sel}`);
    for (const type of ["mousePressed", "mouseReleased"]) {
      await cdp("Input.dispatchMouseEvent", { type, x: c.x, y: c.y, button: "left", clickCount: 1 });
    }
    await dormir(120);
  };
  const enter = async () => {
    await cdp("Input.dispatchKeyEvent", { type: "keyDown", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, text: "\r" });
    await cdp("Input.dispatchKeyEvent", { type: "keyUp", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13 });
    await dormir(120);
  };
  const captura = async (nombre) => {
    if (!dirCapturas) return;
    /* La precarga se desvanece en 0,25 s tras llegar los datos: se captura sin ella. */
    for (let i = 0; i < 40 && await evaluar(`!!document.querySelector("#precarga.on")`); i++) await dormir(100);
    await dormir(350);
    const alto = await evaluar("document.documentElement.scrollHeight");
    const s = await cdp("Page.captureScreenshot", { format: "png", captureBeyondViewport: true,
      clip: { x: 0, y: 0, width: await evaluar("window.innerWidth"), height: Math.min(alto, 6000), scale: 1 } });
    writeFileSync(join(dirCapturas, `${nombre}.png`), Buffer.from(s.result.data, "base64"));
  };
  /* La captura de una sección: desde su borde de arriba, hasta 6000 px. */
  const capturaDe = async (nombre, sel) => {
    if (!dirCapturas) return;
    const caja = await evaluar(`(() => { const n = document.querySelector(${JSON.stringify(sel)}); if (!n) return null;
      n.scrollIntoView({ block: "start" }); const r = n.getBoundingClientRect();
      return { y: Math.max(0, r.top + window.scrollY - 90), h: r.height + 110 }; })()`);
    if (!caja) return;
    await dormir(600);
    const s = await cdp("Page.captureScreenshot", { format: "png", captureBeyondViewport: true,
      clip: { x: 0, y: caja.y, width: await evaluar("window.innerWidth"), height: Math.min(caja.h, 6000), scale: 1 } });
    writeFileSync(join(dirCapturas, `${nombre}.png`), Buffer.from(s.result.data, "base64"));
  };
  /* Siempre una carga nueva: navegar al mismo enlace solo cambia el hash y
   * dejaría puesto lo que la prueba anterior tocó. */
  const ir = async (hash, listo) => {
    await cdp("Page.navigate", { url: "about:blank" });
    await dormir(100);
    await cdp("Page.navigate", { url: `${url}${hash}` });
    await esperar(listo);
    await dormir(250);
  };
  const quieta = () => esperar("!document.documentElement.dataset.moviendo");

  await cdp("Page.enable");
  await cdp("Runtime.enable");
  const salida = {};

  /* ── La lista de rubros ── */
  await ancho(1280);
  await ir("#/categorias", "document.querySelector('#vista .cg-fila')");
  const leerLista = () => evaluar(`({
    nombres: [...document.querySelectorAll("#vista .cg-item:not([hidden]) .cg-nombre")].map((x) => x.textContent),
    texto: document.querySelector("#vista").innerText,
    titulo: (document.querySelector("#vista .cg-titulo") || {}).textContent,
    conteo: document.querySelector("#vista .cg-conteo").textContent,
    hash: location.hash,
    volverOculto: document.getElementById("volver-rubros").hidden,
    enlaces: [...document.querySelectorAll(".cabecera a")].map((a) => ({ texto: a.textContent.trim(), href: a.getAttribute("href"), target: a.target })),
  })`);
  salida.lista = await leerLista();
  const leerPronto = () => evaluar(`(() => {
    const p = document.querySelector("#vista .cg-pronto");
    if (!p) return null;
    const filas = [...p.querySelectorAll(".cg-fila")];
    const rot = p.querySelector(".cg-pronto-rotulo");
    const enfocables = p.querySelectorAll("a, button, input, select, textarea, [tabindex], [contenteditable]");
    const r = rot && rot.getBoundingClientRect();
    const lista = document.querySelector("#vista .cg-lista").getBoundingClientRect();
    return { filas: filas.length, escondidas: p.querySelector(".cg-pronto-filas").getAttribute("aria-hidden"),
      rotulo: rot && rot.textContent, rotuloTag: rot && rot.tagName, enfocables: enfocables.length,
      eventos: filas.map((f) => getComputedStyle(f).pointerEvents), visible: !p.hidden && p.offsetHeight > 0,
      despuesDeLaLista: p.getBoundingClientRect().top >= lista.bottom - 1,
      rotuloSobreLasFilas: !!r && r.top >= p.getBoundingClientRect().top && r.bottom <= p.getBoundingClientRect().bottom,
      desborda: document.documentElement.scrollWidth > window.innerWidth,
      sinNombre: filas.map((f) => f.querySelector(".cg-nombre-vacio").textContent), };
  })()`);
  salida.pronto = await leerPronto();
  await capturaDe("menu-proximamente-escritorio", "#vista .cg-pronto");
  /* Las letras: cargadas desde el propio panel y en uso. */
  await evaluar("document.fonts.ready.then(() => true)");
  salida.fuentes = await evaluar(`({
    cargadas: [...document.fonts].filter((f) => f.status === "loaded").map((f) => f.family.replace(/"/g, "")),
    recursos: performance.getEntriesByType("resource").map((e) => e.name).filter((n) => /\\.woff2?|fonts\\./.test(n)),
    familiaRubro: getComputedStyle(document.querySelector("#vista .cg-nombre")).fontFamily,
  })`);
  await captura("rubros-1280-claro");
  /* El buscador encuentra el rubro por una de sus marcas. */
  await evaluar(`(() => { const i = document.querySelector("#cg-buscar"); i.focus(); i.value = "bci"; i.dispatchEvent(new Event("input")); })()`);
  salida.buscarMarca = await leerLista();
  salida.prontoBuscando = await leerPronto();
  /* El universo y el nombre de la Recomendación, con los campos de C27
   * (`universo`, `nombres_de_dimension`) puestos sobre la respuesta real:
   * se pinta con la misma función que usa la página. */
  salida.conUniverso = await evaluar(`(() => {
    const v = document.createElement("div");
    const datos = { ...GRILLA, universo: { marcas: 437, rubros: 55 },
      nombres_de_dimension: { recomendacion: "Recomendación espontánea" } };
    window.Rubros.pintar(v, datos, () => {});
    const d = window.Rubros.desglose(datos, "banca", () => null, () => {}, () => {});
    return { titulo: v.querySelector(".cg-titulo").textContent, bajada: v.querySelector(".cg-bajada").textContent,
      columnas: [...d.querySelectorAll(".cg-rk-titulo")].map((x) => x.textContent) };
  })()`);
  /* Sin el campo, o con uno a medias: ninguna cifra. */
  salida.sinUniverso = await evaluar(`[{ marcas: null, rubros: 55 }, undefined].map((u) => {
    const v = document.createElement("div");
    const datos = { ...GRILLA };
    if (u === undefined) delete datos.universo; else datos.universo = u;
    window.Rubros.pintar(v, datos, () => {});
    return v.querySelector(".cg-titulo").textContent;
  })`);
  await evaluar(`(() => { const i = document.querySelector("#cg-buscar"); i.value = ""; i.dispatchEvent(new Event("input")); })()`);
  salida.prontoSinBuscar = await leerPronto();
  /* En 360 px: sin desborde y con el rótulo dentro de las filas. */
  await ancho(360);
  await ir("#/categorias", "document.querySelector('#vista .cg-fila')");
  salida.pronto360 = await leerPronto();
  await capturaDe("menu-proximamente-360", "#vista .cg-pronto");
  await ancho(1280, "dark");
  await ir("#/categorias", "document.querySelector('#vista .cg-fila')");
  await capturaDe("menu-proximamente-oscuro", "#vista .cg-pronto");
  await ancho(1280);
  await ir("#/categorias", "document.querySelector('#vista .cg-fila')");
  /* Primer clic marca; el segundo entra. */
  await clic('#vista .cg-fila[data-categoria="banca"] .cg-nombre');
  salida.primerClic = await evaluar(`({ hash: location.hash,
    marcada: [...document.querySelectorAll("#vista .cg-fila.marcada")].map((x) => x.dataset.categoria) })`);
  await clic('#vista .cg-fila[data-categoria="banca"] .cg-nombre');
  await esperar("document.querySelector('#vista .cg-desglose')");
  salida.segundoClic = await evaluar("location.hash");
  /* Con el teclado, Enter entra de una. */
  await ir("#/categorias", "document.querySelector('#vista .cg-fila')");
  await evaluar(`document.querySelector('#vista .cg-fila[data-categoria="universidades"]').focus()`);
  await enter();
  await esperar("document.querySelector('#vista .cg-desglose')");
  salida.conTeclado = await evaluar("location.hash");

  /* ── El desglose de Banca ── */
  await ir("#/categoria/banca", "document.querySelector('#vista .cg-desglose .cg-rk-fila')");
  const leerDesglose = () => evaluar(`({
    titulo: document.querySelector("#vista .cg-des-titulo").textContent,
    columnas: [...document.querySelectorAll("#vista .cg-rk")].map((c) => ({
      titulo: c.querySelector(".cg-rk-titulo").textContent,
      /* Orden de los hijos de la cabecera: título, citas, bajada del rango. */
      cabecera: [...c.querySelector(".cg-rk-cab").children].map((h) => h.className),
      citas: [...c.querySelectorAll(".cg-rk-pregunta")].map((q) => ({
        texto: q.textContent, estilo: getComputedStyle(q).fontStyle })),
      ayuda: c.querySelector(".cg-rk-ayuda").textContent,
      filas: [...c.querySelectorAll(".cg-rk-fila")].map((f) => ({
        marca: f.dataset.marca, nombre: f.querySelector(".cg-rk-nombre").textContent,
        valor: f.querySelector(".cg-rk-val").textContent,
        laurel: !!f.querySelector(".cg-laurel"), logo: !!f.querySelector(".cg-rk-logo .caja-logo"),
        elegida: f.classList.contains("elegida") })),
    })),
    flota: document.querySelector("#vista .cg-flota").classList.contains("activa"),
    resumen: document.querySelector("#vista .cg-foco-resumen").innerText,
    volverOculto: document.getElementById("volver-rubros").hidden,
    texto: document.querySelector("#vista").innerText,
  })`);
  salida.desglose = await leerDesglose();
  await captura("desglose-1280-claro");
  await clic('#vista .cg-rk:nth-child(2) .cg-rk-fila[data-marca="bci"]');
  salida.desgloseElegida = await leerDesglose();
  await clic("#vista .cg-foco-ver");
  await esperar("document.querySelector('#vista .ficha .indice')");
  salida.desdeVerMas = await evaluar("location.hash");

  /* ── La entrada de los medidores: lo que se anima apenas aparece la ficha ── */
  const ANIMADOS_EN_MEDIDORES = `[...new Set(document.getAnimations()
    .map((a) => a.effect && a.effect.target).filter((n) => n && n.closest && n.closest(".medidor"))
    .map((n) => (n.getAttribute("class") || "").split(" ").pop()))].sort()`;
  /* Qué se anima «apenas aparece» se mira EN el cuadro en que aparece, desde
   * dentro de la página, y no «150 ms después» desde el arnés: esas animaciones
   * duran una fracción de segundo y, si entre que el pin existe y la lectura
   * pasa más tiempo del que duran (un CDP lento, el runner cargado), ya
   * terminaron y la lista sale vacía sin que el panel haya cambiado. Se toma
   * la unión de lo animado desde el primer cuadro con el pin y los 5 cuadros
   * siguientes: cuadros, no milisegundos. */
  const OBSERVAR_ENTRADA = `(() => {
    window.__entrada = null;
    const animados = () => ${ANIMADOS_EN_MEDIDORES};
    const cuadro = () => new Promise((r) => requestAnimationFrame(r));
    (async () => {
      while (!document.querySelector("#vista .ficha .indice .medidor .prom-pin")) await cuadro();
      const juntas = new Set(animados());
      for (let i = 0; i < 5; i++) { await cuadro(); animados().forEach((c) => juntas.add(c)); }
      window.__entrada = [...juntas].sort();
    })();
  })()`;
  await cdp("Page.navigate", { url: "about:blank" });
  await dormir(100);
  const observador = await cdp("Page.addScriptToEvaluateOnNewDocument", { source: OBSERVAR_ENTRADA });
  await cdp("Page.navigate", { url: `${url}#/marca/banco-de-chile` });
  await esperar("window.__entrada !== null && window.__entrada !== undefined");
  salida.entrada = await evaluar("window.__entrada");
  await cdp("Page.removeScriptToEvaluateOnNewDocument", { identifier: observador.result.identifier });

  /* ── La ficha ── (con sus fuentes, que llegan aparte) */
  await ir("#/marca/banco-de-chile", "document.querySelector('#vista .ficha .indice .medidor') && document.querySelector('#vista .ficha .fuentes-citadas .cg-carrusel')");
  await quieta();
  const leerFicha = () => evaluar(`(() => {
    const f = document.querySelector("#vista .ficha");
    const t = (s) => [...f.querySelectorAll(s)].map((x) => x.textContent.trim());
    return {
      titulo: t(".cab h2"),
      prefijo: (f.querySelector(".cab h2 .cg-des-rubro") || {}).textContent,
      nombreDelPanel: document.querySelector("#sia-logo .sia-nombre").textContent.trim(),
      ceja: t(".sec-cab .eyebrow"),
      botones: t(".cg-ancla .f-toggle"),
      comparando: t(".cg-ancla .comparando"),
      fotos: f.querySelectorAll(".cg-ancla .cg-fotos > *").length,
      mas: t(".cg-ancla .cg-mas"),
      referencia: t(".cg-ancla .cg-ref"),
      volverAlRubro: [...document.querySelectorAll("#vista .cg-volver-ficha .cg-des-volver")].map((x) => x.textContent.trim()),
      miniTit: t(".franja .mini-tit"),
      dif: t(".medidor .dif"),
      etiquetaProm: [...f.querySelectorAll(".medidor text.prom-etq")].map((x) => [...x.children].map((s) => s.textContent)),
      pines: f.querySelectorAll(".medidor .prom-pin").length,
      brillos: f.querySelectorAll(".medidor g.progreso-brillo").length,
      brillosVisibles: [...f.querySelectorAll(".medidor g.progreso-brillo")].filter((p) => getComputedStyle(p).display !== "none").length,
      instrucciones: t(".card .cg-instruccion"),
      zoom: [...f.querySelectorAll(".franja .cg-zoom")].map((z) => [...z.querySelectorAll("button")].map((b) => ({ label: b.getAttribute("aria-label"), disabled: b.disabled }))),
      medallas: [...f.querySelectorAll(".f-puesto.cg-con-medalla")].map((x) => ({ texto: x.textContent, label: x.getAttribute("aria-label"), laurel: !!x.querySelector(".cg-laurel") })),
      carrusel: !!f.querySelector(".fuentes-citadas .cg-carrusel"),
      carruselTexto: (f.querySelector(".fuentes-citadas .cg-car-texto") || {}).textContent || null,
      carruselOn: [...f.querySelectorAll(".fuentes-citadas .apilada > i.cg-car-on")].map((i) => i.dataset.tipo),
      carruselElegido: [...f.querySelectorAll(".fuentes-citadas .apilada > i.elegido")].map((i) => i.dataset.tipo),
      tiposDeLaBarra: [...f.querySelectorAll(".fuentes-citadas .apilada > i[data-tipo]")].map((i) => i.dataset.tipo),
      ordenPorTipo: [...(f.querySelector(".cg-fuentes-din > .f-sub") || { children: [] }).children].map((x) => x.className),
      cajasPropias: [...f.querySelectorAll(".cajas-propias > div")].map((d) => ({
        titulo: (d.querySelector(".caja-tit") || {}).textContent, cifra: (d.querySelector(".caja-cifra b") || {}).textContent,
        unidad: (d.querySelector(".caja-u") || {}).textContent, pct: (d.querySelector(".caja-pct") || {}).textContent,
        color: !!(d.querySelector(".caja-k") || { style: {} }).style.background })),
      leyPct: [...f.querySelectorAll(".fuentes-citadas .leyenda .ley")].map((l) => ({ c: (l.querySelector(".c") || {}).textContent, p: (l.querySelector(".ley-pct") || {}).textContent })),
      dinamico: [...f.querySelectorAll(".cg-fuentes-din > .f-sub > .sub-cab h3")].map((h) => h.textContent),
      avisos: t(".cg-error-dibujo"),
      /* Dónde empieza cada franja del índice en cada tarjeta (px desde arriba). */
      zonas: Object.fromEntries(["cab", "puesto", "instr", "medidor", "franja"].map((z) =>
        [z, [...f.querySelectorAll(".indice > .card .cg-zona-" + z)].map((n) => Math.round(n.getBoundingClientRect().top))])),
      /* La cabecera negra de cada tarjeta: fondo de la franja de cabecera y
       * de la del puesto, y color del título. */
      cabeceraNegra: [...f.querySelectorAll(".indice > .card")].map((c) => ({
        fondo: getComputedStyle(c.querySelector(".cg-zona-cab")).backgroundColor,
        fondoPuesto: getComputedStyle(c.querySelector(".cg-zona-puesto")).backgroundColor,
        titulo: getComputedStyle(c.querySelector(".cg-zona-cab h3")).color })),
      /* En qué franja quedó cada pieza de cada tarjeta. */
      piezas: [...f.querySelectorAll(".indice > .card")].map((c) => Object.fromEntries(
        [["puesto", ".f-puesto"], ["instruccion", ".cg-instruccion"], ["medidor", ".medidor"], ["franja", ".franja"], ["ayuda", "details.f-ayuda"]]
          .map(([k, s]) => { const n = c.querySelector(s); const z = n && n.closest(".cg-zona");
            return [k, z ? z.className.replace("cg-zona cg-zona-", "") : null]; }))),
      primeraZona: [...f.querySelectorAll(".indice > .card")].map((c) => (c.firstElementChild && c.firstElementChild.className) || ""),
      texto: f.innerText,
      /* El título de la última subsección con contenido de «De dónde sacan las IA lo que dicen». */
      ultimaDeFuentes: (() => { const subs = [...f.querySelectorAll(".fuentes-citadas .f-sub")].filter((x) => x.innerText.trim());
        const u = subs[subs.length - 1]; const h = u && u.querySelector("h3"); return h ? h.textContent : null; })(),
      hash: location.hash,
      volverOculto: document.getElementById("volver-rubros").hidden,
    };
  })()`);
  salida.ficha = await leerFicha();
  await captura("ficha-1280-claro");
  /* El carrusel: desde «todas», la flecha siguiente elige el primer tipo (filtra); «Ver todas» quita el filtro. */
  await clic('.fuentes-citadas .cg-car-flecha[aria-label="Tipo siguiente"]');
  { const x = await leerFicha(); salida.carruselTrasFlecha = { on: x.carruselOn, elegido: x.carruselElegido, texto: x.carruselTexto }; }
  await clic(".fuentes-citadas .cg-car-todas").catch(() => { /* sin «Ver todas»: lo dice el test */ });
  { const x = await leerFicha(); salida.carruselTrasTodas = { on: x.carruselOn, elegido: x.carruselElegido, texto: x.carruselTexto }; }
  /* El zoom con los botones: + acerca, − vuelve. */
  /* El eje y el ancho del dibujo: acercar ensancha el dibujo dentro de su pista. */
  const ejeFranja = () => evaluar(`(() => { const s = document.querySelector("#vista .franja svg");
    return [...s.querySelectorAll("text")].map((t) => t.textContent).join("|") + " · ancho " + s.getAttribute("viewBox").split(" ")[2] + " · " + document.querySelector("#vista .franja .cg-zoom-nivel").textContent; })()`);
  const ejeAntes = await ejeFranja();
  await clic('#vista .franja .cg-zoom button[aria-label="Acercar"]');
  await quieta();
  const ejeCerca = await ejeFranja();
  const tras = (await leerFicha()).zoom[0];
  await clic('#vista .franja .cg-zoom button[aria-label="Alejar"]');
  await quieta();
  const ejeVuelta = await ejeFranja();
  /* Hasta el tope: en pantallas anchas la franja parte en ×1 aunque la tarjeta sea angosta. */
  for (let k = 0; k < 3; k++) await clic('#vista .franja .cg-zoom button[aria-label="Alejar"]');
  await quieta();
  salida.zoom = { ejeAntes, ejeCerca, tras, ejeVuelta, ejeAlejada: await ejeFranja(), final: (await leerFicha()).zoom[0] };
  /* «Volver al rubro». */
  await clic("#vista .cg-volver-ficha .cg-des-volver");
  await esperar("document.querySelector('#vista .cg-desglose')");
  salida.volverAlRubro = await evaluar("location.hash");

  /* ── Comparar: el diálogo único ── */
  await ir("#/marca/banco-de-chile", "document.querySelector('#vista .ficha .cg-ancla .f-toggle')");
  await clic("#vista .ficha .cg-ancla .f-toggle");
  await esperar("document.querySelector('#elegir-marca[open] .op-marca input')");
  const leerDialogo = () => evaluar(`({
    titulo: document.getElementById("elegir-tit").textContent,
    pie: document.getElementById("elegir-pie").innerText,
    aplicar: (document.querySelector("#elegir-pie .aplicar") || {}).textContent,
    base: (() => { const b = document.getElementById("elegir-base"); return b && !b.hidden ? (b.querySelector(".nom") || {}).textContent : null; })(),
    quitar: (() => { const q = document.querySelector("#elegir-pie .quitar"); return q ? { texto: q.textContent, apagado: q.disabled } : null; })(),
    aplicarOculto: !!(document.querySelector("#elegir-pie .aplicar") || {}).hidden,
    propiaFija: (() => { const l = [...document.querySelectorAll("#elegir-cuerpo .op-marca")].find((x) => x.dataset.marca === "banco-de-chile"); return l ? { marcada: l.caja.checked, apagada: l.caja.disabled } : null; })(),
  })`);
  salida.dialogoVacio = await leerDialogo();
  await clic('#elegir-cuerpo .op-marca[data-marca="bci"] input');
  salida.dialogoUna = await leerDialogo();
  await clic('#elegir-cuerpo .op-marca[data-marca="santander-chile"] input');
  salida.dialogoDos = await leerDialogo();
  await clic("#elegir-pie .aplicar");
  await esperar("document.querySelector('#vista .ficha.con-cartera')");
  await quieta();
  salida.conDos = await leerFicha();
  /* Cuatro comparadas: tres logos y «+1». */
  await ir("#/marca/banco-de-chile?vs=bci&cartera=santander-chile,bancoestado,itau-chile", "document.querySelector('#vista .ficha.con-cartera .cg-par')");
  await quieta();
  salida.conCuatro = await leerFicha();
  await captura("comparacion-1280-claro");
  /* Con una sola: contra esa marca y el promedio del rubro. */
  await ir("#/marca/banco-de-chile?vs=bci", "document.querySelector('#vista .ficha.comparando .cg-par')");
  await quieta();
  salida.conUna = await leerFicha();
  /* «Quitar comparación»: sin ninguna marca elegida. */
  await clic("#vista .ficha .cg-ancla .f-toggle");
  await esperar("document.querySelector('#elegir-marca[open] .op-marca input')");
  await clic('#elegir-cuerpo .op-marca[data-marca="bci"] input');
  salida.dialogoQuitar = await leerDialogo();
  await clic("#elegir-pie .aplicar");
  await esperar("!document.querySelector('#vista .ficha.comparando')");
  salida.trasQuitar = await leerFicha();
  /* «Borrar comparación» desmarca todo; y el interruptor, solo, deja de comparar. */
  await ir("#/marca/banco-de-chile?vs=bci&cartera=santander-chile", "document.querySelector('#vista .ficha.con-cartera .cg-par')");
  await clic("#vista .ficha .cg-ancla .f-toggle .cg-cambiar");
  await esperar("document.querySelector('#elegir-marca[open] .op-marca input')");
  salida.dialogoConDos = await leerDialogo();
  await clic("#elegir-pie .quitar");
  salida.dialogoBorrado = await leerDialogo();
  salida.dialogoBorrado.marcadas = await evaluar(`[...document.querySelectorAll("#elegir-cuerpo .op-marca input")].filter((c) => c.checked).length`);
  await evaluar(`document.getElementById("elegir-cerrar").click()`);
  await esperar("!document.querySelector('#elegir-marca[open]')");
  await clic("#vista .ficha .cg-ancla .f-toggle .interruptor");
  await esperar("!document.querySelector('#vista .ficha.comparando')");
  salida.trasInterruptor = { ...(await leerFicha()), dialogoAbierto: await evaluar("!!document.querySelector('#elegir-marca[open]')") };

  /* ── Robustez: un bloque que falla no se lleva la ficha ── */
  /* Las fuentes llegan aparte: se espera a que estén antes de romper el índice,
   * o con la máquina cargada se mediría una ficha a medio llegar. */
  await ir("#/marca/banco-de-chile", "document.querySelector('#vista .ficha .indice .medidor') && document.querySelector('#vista .ficha .fuentes-citadas .cg-carrusel')");
  await evaluar(`(() => { window.tarjetaDeVisibilidad = () => { throw new Error("prueba"); };
    const E = FICHA; pintarFichaComparada(E); })()`);
  await dormir(200);
  salida.conFalla = await leerFicha();

  /* ── Movimiento reducido: el brillo se apaga ── */
  await ancho(1280, "light", true);
  await ir("#/marca/banco-de-chile", "document.querySelector('#vista .ficha .indice .medidor')");
  salida.sinMovimiento = { brillos: (await leerFicha()).brillos, visibles: (await leerFicha()).brillosVisibles,
    entrada: await evaluar(ANIMADOS_EN_MEDIDORES) };

  /* ── Oscuro y teléfono: sin scroll horizontal ── */
  salida.anchos = {};
  /* Con capturas pedidas, también 1280 en claro (las fuentes no se capturan más arriba). */
  for (const [w, esquema] of [[360, "light"], [360, "dark"], [1280, "dark"], ...(dirCapturas ? [[1280, "light"]] : [])]) {
    await ancho(w, esquema, true);
    for (const [nombre, hash, listo] of [
      ["rubros", "#/categorias", "document.querySelector('#vista .cg-fila')"],
      ["desglose", "#/categoria/banca", "document.querySelector('#vista .cg-rk-fila')"],
      ["ficha", "#/marca/banco-de-chile", "document.querySelector('#vista .ficha .indice .medidor')"],
      ["comparacion", "#/marca/banco-de-chile?vs=bci&cartera=santander-chile,bancoestado", "document.querySelector('#vista .ficha.con-cartera .cg-par')"],
    ]) {
      await ir(hash, listo);
      salida.anchos[`${nombre}-${w}-${esquema}`] = await evaluar(`({ scroll: document.documentElement.scrollWidth,
        fondo: getComputedStyle(document.body).backgroundColor,
        portada: document.querySelector(".cg-portada") ? getComputedStyle(document.querySelector(".cg-portada")).backgroundColor : null,
        fila: document.querySelector(".cg-fila") ? getComputedStyle(document.querySelector(".cg-fila")).backgroundColor : null })`);
      await captura(`${nombre}-${w}-${esquema === "light" ? "claro" : "oscuro"}`);
      if (nombre === "ficha") {
        await esperar("document.querySelector('#vista .fuentes-citadas .cg-fuentes-din')");
        await capturaDe(`fuentes-${w}-${esquema === "light" ? "claro" : "oscuro"}`, "#vista .fuentes-citadas");
      }
    }
  }
  /* ── Teléfono: «Por plataforma» con zoom ── */
  await ancho(360, "light", true);
  await ir("#/marca/banco-de-chile", "document.querySelector('#vista .ficha .indice .sups:not(.radar) .barras-pista')");
  salida.barrasZoom = await evaluar(`(async () => {
    const sups = document.querySelector("#vista .ficha .indice .sups:not(.radar)");
    const pista = sups.querySelector(".barras-pista"), mas = sups.querySelector(".barras-zoom .cg-mas-zoom"), menos = sups.querySelector(".barras-zoom .cg-menos");
    const cuadro = () => new Promise((r) => requestAnimationFrame(() => r()));
    const leer = () => ({ nivel: sups.querySelector(".barras-zoom .cg-zoom-nivel").textContent, ancho: pista.scrollWidth, vis: pista.clientWidth,
      menosApagado: menos.disabled, zoomVisible: getComputedStyle(sups.querySelector(".barras-zoom")).display !== "none" });
    const out = { inicio: leer() };
    mas.click(); await cuadro(); out.acercada = leer();
    menos.click(); await cuadro(); out.vuelta = leer();
    return out;
  })()`);
  /* ── Teléfono: la franja parte acercada y se recorre con su pista ── */
  salida.franjaTelefono = await evaluar(`(() => {
    const f = document.querySelector("#vista .ficha .indice .franja");
    const pista = f.querySelector(".franja-pista");
    return { nivel: f.querySelector(".cg-zoom-nivel").textContent, ancho: pista.scrollWidth, vis: pista.clientWidth,
      riel: !!f.querySelector(".franja-riel .franja-mapa"), pasos: f.querySelectorAll(".cg-pasos button").length };
  })()`);
  /* ── Teléfono: cada tarjeta del índice es una fila que se desliza de lado ── */
  salida.carrilTelefono = await evaluar(`(() => [...document.querySelectorAll("#vista .ficha .indice > .card")].map((c) => {
    const carril = c.querySelector(":scope > .cg-carril");
    const d = carril && carril.querySelector(".cg-panel-ayuda details.f-ayuda");
    return { hijos: [...c.children].map((n) => n.className),
      paneles: carril ? [...carril.children].map((p) => p.className) : null,
      desplaza: carril ? getComputedStyle(carril).overflowX : null,
      sobra: carril ? carril.scrollWidth - carril.clientWidth : null,
      puestoArriba: !!c.querySelector(":scope > .cg-zona-cab .cg-zona-puesto .f-puesto"),
      ayudaAbierta: d ? d.open : null, columnas: d ? d.style.columns : null, sigue: d ? d.querySelectorAll(".cg-sigue").length : 0,
      desliza: !!c.querySelector(":scope > .cg-desliza"),
      radar: !!c.querySelector(".radar .arana-caja > .arana-graf > svg.arana") };
  }))()`);
  /* El título de «¿Cómo se lee?» no la cierra en el teléfono. */
  salida.ayudaTelefonoTrasClic = await evaluar(`(async () => {
    const cuadro = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())));
    const s = document.querySelector("#vista .ficha .indice .cg-panel-ayuda summary");
    if (!s) return null;
    s.click(); await cuadro();
    return s.parentElement.open;
  })()`);
  /* ── Teléfono: el carrusel de tipos parte en «todas» y sus flechas eligen el tipo ── */
  await ir("#/marca/banco-de-chile", "document.querySelector('#vista .fuentes-citadas .cg-carrusel')");
  salida.carruselTelefono = await evaluar(`(async () => {
    const sec = document.querySelector("#vista .fuentes-citadas");
    const cuadro = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())));
    const leer = () => ({ texto: sec.querySelector(".cg-car-texto").textContent,
      enFila: !!sec.querySelector(".cg-ley-fila > .leyenda"), nota: (sec.querySelector(".cg-ley-fila .cg-ley-nota") || {}).textContent || null,
      filtrando: !!sec.querySelector(".apilada.filtrando"), primero: (sec.querySelector(".apilada > i[data-tipo]") || {}).dataset.tipo,
      elegido: [...sec.querySelectorAll(".apilada > i.elegido")].map((i) => i.dataset.tipo) });
    const out = { inicio: leer() };
    sec.querySelector('.cg-car-flecha[aria-label="Tipo siguiente"]').click(); await cuadro();
    out.trasFlecha = leer();
    return out;
  })()`);
  salida.errores = errores;
  process.stdout.write(JSON.stringify(salida));
  ws.close();
}

main().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exitCode = 1; })
  .finally(() => {
    proc.kill();
    /* La limpieza NO puede voltear el test: Chrome sigue escribiendo su perfil un rato. */
    setTimeout(() => { try { rmSync(perfil, { recursive: true, force: true }); } catch { /* sin limpiar */ } }, 300);
  });
