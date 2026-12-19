/* Mira el MOVIMIENTO de los gráficos de la ficha en un navegador de verdad.
 *
 * Lo que solo la pantalla dice:
 *
 * 1. Al terminar de moverse, cada gráfico es exactamente el de sin movimiento
 *    (`prefers-reduced-motion: reduce`): mismos atributos de dibujo, mismos
 *    estilos, mismas cajas en pantalla y el mismo texto, en cuatro
 *    situaciones (sin comparar, con `?vs=`, con cartera y al quitar la
 *    comparación con el interruptor).
 * 2. Sin movimiento, el estado final es inmediato: lo primero que se ve ya es
 *    lo último, y la página nunca dice que algo se mueve.
 * 3. Con movimiento, lo primero que se ve NO es lo último (si no, el punto 1
 *    no probaría nada) y, al cambiar de marca comparada, la serie nueva parte
 *    del valor que tenía la anterior, no del cero.
 * 4. Cambios seguidos (alternar la comparación cinco veces) terminan en el
 *    estado correcto y sin nada moviéndose.
 * 5. A 390 px, mientras se mueve, no hay scroll horizontal.
 * 6. Cambiar de tema cruza los colores (con movimiento) o los cambia de una
 *    vez (sin él).
 *
 *   node animaciones_arnes_panel.mjs <url> <chrome> <marca> <vs> <otra-vs> <cartera,separada>
 *        [--capturas <carpeta>]
 *
 * Con `--capturas` además fotografía la aparición y un cambio de comparación
 * en tres instantes (inicio, mitad y final), en escritorio y teléfono, con un
 * reloj de cuadros controlado por el arnés, y una captura sin movimiento.
 *
 * Chrome headless por CDP, sin paquetes de npm. Imprime JSON por stdout;
 * quien asevera es pytest.
 */
import { mkdtempSync, readFileSync, rmSync, existsSync, mkdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const [url, chrome, marca, vs, otraVs, carteraCsv] = process.argv.slice(2, 8);
const cartera = carteraCsv.split(",").filter(Boolean);
const iCap = process.argv.indexOf("--capturas");
const dirCapturas = iCap > 0 ? process.argv[iCap + 1] : null;

const perfil = perfilTemporal("animaciones-panel");
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=1280,900", "--remote-debugging-port=0",
  `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1, EXCLUDE localhost",
  "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] }); // stderr: lo lee esperarPuerto

const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

const puerto = () => esperarPuerto(perfil, proc);

/* Antes de que corra nada de la página: la foto de los gráficos, si la página
 * dijo alguna vez que algo se movía, y la PRIMERA foto con la ficha entera
 * (índice y fuentes), tomada en el mismo instante en que se insertan, antes
 * de cualquier cuadro. */
const ESPIA = `(() => {
  const ATRIBUTOS = ["d", "points", "cx", "cy", "x", "y", "r", "width", "height", "x1", "x2", "y1", "y2"];
  /* Un nodo dibujado, con su caja relativa a la ficha \`o\`: lo que cambia arriba
   * de ella (la cabecera del panel, que llega aparte) no es de la ficha. */
  const nodo = (n, o) => {
    const a = {};
    if (n instanceof SVGElement) ATRIBUTOS.forEach((k) => { if (n.hasAttribute(k)) a[k] = n.getAttribute(k); });
    const r = n.getBoundingClientRect();
    return { tag: n.tagName, clase: n.getAttribute("class") || "", mueve: n.dataset ? n.dataset.mueve || null : null,
      attrs: a, estilo: n.getAttribute("style") || "", txt: n.dataset && n.dataset.mueve ? n.textContent : null,
      /* Un nodo sin caja (un <title>, lo que está dentro de un <details>
       * cerrado) no tiene posición: su 0,0 es el de la ventana. */
      caja: r.width || r.height ? [r.x - o.x, r.y - o.y, r.width, r.height].map((v) => Math.round(v * 100) / 100) : null };
  };
  window.__foto = () => {
    const f = document.querySelector("#vista .ficha");
    if (!f) return null;
    const nodos = [];
    const o = f.getBoundingClientRect();
    /* Solo lo que tiene gráficos: la zona cualitativa llega después y no se mueve. */
    const partes = [...f.querySelectorAll(".indice, .cartera, .fuentes-citadas")];
    partes.forEach((p) => p.querySelectorAll("*").forEach((n) => {
      /* El brillo del arco es decorativo y no existe sin movimiento. */
      if (n.closest && n.closest(".progreso-brillo, linearGradient, defs")) return;
      nodos.push(nodo(n, o));
    }));
    return { nodos, texto: partes.map((p) => p.textContent).join(" | "), clase: f.className };
  };
  /* Medir en CUADROS, no en reloj. La página avanza cada serie en
   * \`requestAnimationFrame\` según el tiempo del cuadro: con WebGL por software
   * y la CPU repartida, un cuadro puede durar más que todo el movimiento
   * (600 ms) y una foto tomada «dos cuadros después» en un callback que corre
   * DETRÁS del de la página ya veía el final. Aquí los ganchos del espía corren
   * al EMPEZAR cada cuadro, antes de cualquier callback de la página: ven lo
   * que se pintó en el cuadro anterior, sin importar cuánto duró. */
  const rafNativo = window.requestAnimationFrame.bind(window);
  let tsCuadro = -1;
  let ganchos = [];
  const alEmpezarElCuadro = (ts) => {
    if (ts === tsCuadro) return; // ya empezó: todos los callbacks de un cuadro reciben el mismo ts
    const previo = tsCuadro;
    tsCuadro = ts;
    const toca = ganchos.filter((g) => ts > g.desde);
    ganchos = ganchos.filter((g) => !(ts > g.desde));
    toca.forEach((g) => g.f(ts, previo));
  };
  window.requestAnimationFrame = (f) => rafNativo((ts) => { alEmpezarElCuadro(ts); f(ts); });
  /** \`f(ts, tsDelCuadroAnterior)\` al empezar el próximo cuadro. */
  const alProximoCuadro = (f) => { ganchos.push({ desde: tsCuadro, f }); rafNativo(alEmpezarElCuadro); };
  /** \`f\` al empezar el n-ésimo cuadro desde ahora. */
  const trasCuadros = (n, f) => alProximoCuadro(n <= 1 ? f : () => trasCuadros(n - 1, f));
  /** Desde el próximo cuadro, \`f(transcurrido, transcurridoDelAnterior)\` al empezar cada uno
   *  (ms de tiempo de cuadro desde el primero), mientras devuelva true. */
  window.__cadaCuadro = (f) => {
    let t0 = null;
    const paso = (ts, previo) => {
      if (t0 === null) t0 = ts;
      if (f(ts - t0, previo === -1 || previo < t0 ? null : previo - t0)) alProximoCuadro(paso);
    };
    alProximoCuadro(paso);
  };
  window.__mov = { vio: false, temprano: null, tempranoIndice: null, primeras: {}, tema: false };
  window.__pedidas = [];
  const traer = window.fetch;
  window.fetch = (...a) => { window.__pedidas.push(String(a[0])); return traer(...a); };
  /* Sigue al nodo «sel» a través de un repintado que dispara «accion»: lo
   * que mostraba el viejo (antes, y al salir), lo primero que muestra el
   * nuevo (en el instante en que se inserta) y una muestra por cuadro. */
  window.__seguir = (sel, leer, accion) => new Promise((listo) => {
    const viejo = document.querySelector(sel);
    const out = { antes: viejo ? leer(viejo) : null, viejoAlSalir: null, primero: null, clave: null, muestras: [] };
    let nuevo = null;
    const obs = new MutationObserver(() => {
      const a = document.querySelector(sel);
      if (!a || a === viejo || nuevo) return;
      nuevo = a;
      obs.disconnect();
      out.primero = leer(a);
      out.viejoAlSalir = viejo ? leer(viejo) : null;
      out.clave = a.dataset.mueve || null;
      /* Una muestra al empezar cada cuadro, durante 900 ms de tiempo de cuadro y al
       * menos 4 cuadros: con cuadros lentos no se queda sin ver el paso intermedio. */
      window.__cadaCuadro((t) => {
        if (!a.isConnected) { listo(out); return false; }
        out.muestras.push(leer(a));
        if (t < 900 || out.muestras.length < 4) return true;
        listo(out);
        return false;
      });
    });
    obs.observe(document.getElementById("vista"), { subtree: true, childList: true });
    accion();
    setTimeout(() => { if (!nuevo) { obs.disconnect(); listo(out); } }, 8000);
  });
  const lista = () => !!document.querySelector("#vista .ficha .indice .medidor") &&
    !document.querySelector("#vista .ficha[aria-busy]") &&
    !!document.querySelector("#vista .ficha .fuentes-citadas .apilada") &&
    !(document.querySelector("#vista .ficha .cartera") && document.querySelector("#vista .ficha .c-fuentes .nota.tenue"));
  /* Desde que aparecen en el primer reloj, el último instante en que cambia
   * el trazo de cada arco (ms; cuenta el arco o su punto). */
  const seguirArcos = () => {
    if (window.__arcos) return;
    const card = document.querySelector("#vista .ficha .indice .card");
    const c = card && card.querySelector(".medidor path.progreso.comparada");
    const p = card && card.querySelector(".medidor path.progreso:not(.comparada)");
    if (!c || !p) return;
    /* Por arco, en tiempo de cuadro desde el primero: el último cuadro en que
     * todavía iba en camino y el cuadro en que quedó quieto. La duración de la
     * página cae entre los dos, duren lo que duren los cuadros. */
    const out = { propia: [0, 0], comparada: [0, 0], listo: false };
    window.__arcos = out;
    const leer = (n) => [n.getAttribute("d"), n.nextElementSibling ? ["cx", "cy", "r"].map((a) => n.nextElementSibling.getAttribute(a)).join() : ""].join("|");
    let ult = [leer(p), leer(c)];
    window.__cadaCuadro((t, anterior) => {
      /* Lo que se ve al empezar este cuadro lo pintó el anterior. */
      const v = [leer(p), leer(c)];
      if (anterior !== null) {
        if (v[0] !== ult[0]) out.propia = [out.propia[1], Math.round(anterior)];
        if (v[1] !== ult[1]) out.comparada = [out.comparada[1], Math.round(anterior)];
      }
      ult = v;
      if (t < 3500) return true;
      out.listo = true;
      return false;
    });
  };
  /* Lo primero que se PINTA de cada serie, por clave: al empezar el segundo
   * cuadro desde que se insertó (en el primero la página toma su tiempo de
   * partida y pinta el punto de partida; lo pintado incluye lo que hicieron los
   * observadores de tamaño). Cada sección llega por su cuenta, así que cada
   * serie se mira desde su propia llegada. */
  const anotarPrimeras = (mutaciones) => {
    const nuevos = [];
    mutaciones.forEach((m) => m.addedNodes.forEach((a) => {
      if (!a.querySelectorAll) return;
      if (a.dataset && a.dataset.mueve) nuevos.push(a);
      a.querySelectorAll("[data-mueve]").forEach((n) => nuevos.push(n));
    }));
    if (!nuevos.length) return;
    trasCuadros(2, () => {
      const f = document.querySelector("#vista .ficha");
      if (!f) return;
      const o = f.getBoundingClientRect();
      nuevos.forEach((n) => {
        const k = n.dataset.mueve;
        if (n.isConnected && f.contains(n) && !(k in window.__mov.primeras)) window.__mov.primeras[k] = nodo(n, o);
      });
    });
  };
  new MutationObserver((mutaciones) => {
    anotarPrimeras(mutaciones);
    seguirArcos();
    if (document.documentElement.dataset.moviendo) window.__mov.vio = true;
    if (document.documentElement.classList.contains("cambiando-tema")) window.__mov.tema = true;
    if (!window.__mov.tempranoIndice && document.querySelector("#vista .ficha .indice .medidor") &&
      !document.querySelector("#vista .ficha[aria-busy]")) window.__mov.tempranoIndice = window.__foto();
    /* La primera imagen que se PINTA con la ficha entera: al empezar el
     * segundo cuadro desde que está lista, antes de que la página avance su
     * movimiento en ese cuadro (cambiar la comparación por algo ya pedido se
     * resuelve sin pintar en el medio). Lo que el navegador pintó incluye lo
     * que hicieron los observadores de tamaño, que corren después de los
     * cuadros de animación y antes de pintar. */
    if (!window.__mov.temprano && !window.__mov.agendada && lista()) {
      window.__mov.agendada = true;
      trasCuadros(2, () => { window.__mov.temprano = window.__foto(); window.__mov.agendada = false; });
    }
  }).observe(document, { subtree: true, childList: true, attributes: true, attributeFilter: ["data-moviendo", "class", "aria-busy"] });
})();`;

/* Un reloj de cuadros que mueve el arnés: \`__avanzar(ms)\` corre los
 * cuadros pendientes en pasos de 16 ms. Solo para las capturas. */
const RELOJ = `(() => {
  let ahora = 0, cola = [], n = 0;
  window.requestAnimationFrame = (f) => { cola.push([++n, f]); return n; };
  window.cancelAnimationFrame = (id) => { cola = cola.filter((x) => x[0] !== id); };
  window.__avanzar = (ms) => {
    const fin = ahora + ms;
    do {
      ahora = Math.min(fin, ahora + 16);
      const c = cola; cola = [];
      c.forEach(([, f]) => f(ahora));
    } while (ahora < fin);
  };
})();`;

/* Lo decorativo que se repite sin fin (el brillo que sube por el arco, el
 * aro de luz de «Comparar») no es «algo que se mueve hacia su valor»: no
 * cuenta para «quieta». Se apaga con movimiento reducido. */
const QUIETA = `!document.documentElement.dataset.moviendo
  && document.getAnimations().filter((a) => !(a.effect && a.effect.getTiming && a.effect.getTiming().iterations === Infinity)).length === 0
  && (typeof MOVIENDO === "undefined" || MOVIENDO.size === 0)`;

async function main() {
  const p = await puerto();
  const info = await (await fetch(`http://127.0.0.1:${p}/json/list`)).json();
  const blanco = info.find((t) => t.type === "page");
  const ws = new WebSocket(blanco.webSocketDebuggerUrl);
  await new Promise((ok, mal) => { ws.onopen = ok; ws.onerror = mal; });
  let n = 0;
  const pend = new Map();
  let cargada = false;
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pend.has(msg.id)) { pend.get(msg.id)(msg); pend.delete(msg.id); }
    else if (msg.method === "Page.loadEventFired") cargada = true;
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

  /* Hasta 30 s: contra los datos reales con la caché fría, las fuentes tardan. */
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
    if (!f.querySelector(".fuentes-citadas .apilada")) return false;
    if (f.querySelector(".cartera") && f.querySelector(".c-fuentes .nota.tenue")) return false;
    return true;
  })()`;
  const quieta = async () => { await esperar(LISTA); await esperar(QUIETA, 150); await dormir(60); return evaluar(QUIETA); };
  const movimiento = (sin) => cdp("Emulation.setEmulatedMedia", { features: [
    { name: "prefers-reduced-motion", value: sin ? "reduce" : "no-preference" }] });
  const ancho = (w, alto = 900) => cdp("Emulation.setDeviceMetricsOverride", { width: w, height: alto, deviceScaleFactor: 1, mobile: w < 600 });
  /* Un documento limpio por dirección. */
  const abrir = async (hash) => {
    cargada = false;
    await cdp("Page.navigate", { url: "about:blank" });
    for (let i = 0; i < 100 && !cargada; i++) await dormir(30);
    cargada = false;
    await cdp("Page.navigate", { url: `${url}${hash}` });
    for (let i = 0; i < 200 && !cargada; i++) await dormir(50);
  };
  const qVs = (b) => `?vs=${encodeURIComponent(b)}`;
  const H = {
    sin: `#/marca/${marca}`,
    vs: `#/marca/${marca}${qVs(vs)}`,
    cartera: `#/marca/${marca}${qVs(vs)}&cartera=${cartera.map(encodeURIComponent).join(",")}`,
  };
  /* Una situación: cómo se llega y cuándo está. `quitar` llega con clics. */
  const llegar = async (sit) => {
    let pedidasAntes = null;
    if (sit === "quitar") {
      await abrir(H.vs);
      await quieta();
      /* La zona cualitativa ya llegó (oculta): al quitar la comparación vuelve sin pedirse. */
      await esperar(`!!document.querySelector("#vista .ficha > [data-solo-marca]")`);
      pedidasAntes = await evaluar(`window.__pedidas.length`);
      /* «Quitar comparación»: el botón abre el diálogo, se desmarca todo y se aplica. */
      await evaluar(`document.querySelector(".comparar .f-toggle").click()`);
      await esperar(`!!document.querySelector("#elegir-marca[open] .op-marca input")`);
      await evaluar(`window.__mov.temprano = null; window.__mov.tempranoIndice = null; window.__mov.primeras = {};
        document.querySelectorAll("#elegir-cuerpo .op-marca input").forEach((c) => {
          if (c.checked && !c.disabled) { c.checked = false; c.dispatchEvent(new Event("change")); } });
        document.querySelector("#elegir-pie .aplicar").click()`);
      await esperar(`!document.querySelector("#vista .ficha.comparando")`);
    } else {
      await abrir(H[sit]);
    }
    const quieto = await quieta();
    return { final: await evaluar(`window.__foto()`), temprano: await evaluar(`window.__mov.temprano`),
      pedidasAlQuitar: pedidasAntes === null ? null : await evaluar(`window.__pedidas.slice(${pedidasAntes})`),
      /* Lo que se ve de la ficha: cada título (de sección, de subsección, de
       * bloque y de cada detalle desplegable) que ocupa lugar en pantalla. */
      inventario: await evaluar(`[...document.querySelectorAll("#vista .ficha :is(h2, h3, .mini-tit, summary)")]
        .filter((n) => n.getClientRects().length > 0).map((n) => n.textContent.trim())`),
      /* Cada marca una sola vez: en la pastilla de «Comparando», cada logo de
       * \`.cg-fotos\`; en la sección de tu selección, cada chip. */
      chips: await evaluar(`[...document.querySelectorAll("#vista .ficha .comparar .cg-fotos > *, #vista .ficha .c-chip")].map((c) => {
        /* El texto que NO es el monograma: las iniciales ya cuentan como monograma. */
        const t = [...c.childNodes].filter((n) => n.nodeName !== "BUTTON" && !(n.querySelector && n.querySelector(".monograma, img")))
          .map((n) => n.textContent).join("").trim();
        return { texto: t, imagenes: c.querySelectorAll("img").length, monogramas: c.querySelectorAll(".monograma").length,
          alt: [...c.querySelectorAll("img")].map((i) => i.alt) };
      })`),
      tempranoIndice: await evaluar(`window.__mov.tempranoIndice`),
      primeras: await evaluar(`Object.values(window.__mov.primeras)`),
      vio: await evaluar(`window.__mov.vio`), quieto, hash: await evaluar(`location.hash`) };
  };

  const salida = { situaciones: {} };
  await ancho(1280);
  for (const sit of ["sin", "vs", "cartera", "quitar"]) {
    await movimiento(true);
    const sinMov = await llegar(sit);
    await movimiento(false);
    const conMov = await llegar(sit);
    salida.situaciones[sit] = { sinMov, conMov };
  }

  /* Cuánto tarda cada arco del primer reloj en quedar quieto al abrir una
   * comparación: la marca de la ficha, la duración común; la comparada, la suya. */
  await movimiento(false);
  await abrir(H.vs);
  await esperar(`!!(window.__arcos && window.__arcos.listo)`, 200);
  salida.duraciones = await evaluar(`window.__arcos`);
  await quieta();

  /* El filtro de fuentes: un clic en un tipo mueve las barras por
   * plataforma en 2 s. Se mide el último cambio de ancho de un tramo. */
  await abrir(H.sin);
  await quieta();
  salida.filtroFuentes = await evaluar(`new Promise((listo) => {
    const sec = document.querySelector("#vista .ficha .fuentes-citadas");
    const tipo = [...sec.querySelectorAll(".apilada:not(.sm) > i[data-tipo]")][1].dataset.tipo;
    const leer = () => [...sec.querySelectorAll(".por-sup .apilada.sm > i")].map((i) => i.style.flexGrow + "|" + i.style.width + "|" + i.style.flexBasis).join(";");
    /* En tiempo de cuadro, como los arcos: [último cuadro en camino, cuadro quieto]. */
    let ult = null, cuadros = [0, 0];
    sec.querySelector('.apilada:not(.sm) > i[data-tipo="' + tipo + '"]').click();
    ult = leer();
    window.__cadaCuadro((t, anterior) => {
      const v = leer();
      if (anterior !== null && v !== ult) { cuadros = [cuadros[1], Math.round(anterior)]; ult = v; }
      if (t < 3500) return true;
      listo({ cuadros });
      return false;
    });
  })`);
  await quieta();

  /* Cambiar de marca comparada: cada serie nueva parte de lo que se veía. */
  const ARCO = "#vista .ficha .indice .card path.progreso.comparada";
  const d = `(n) => n.getAttribute("d")`;
  const recorte = `(n) => n.style.clipPath`;
  const seguir = (sel, leer, hash) => evaluar(`window.__seguir(${JSON.stringify(sel)}, ${leer},
    () => { location.hash = ${JSON.stringify(hash)}; })`);
  const H_OTRA = `#/marca/${marca}${qVs(otraVs)}`;
  await movimiento(false);
  await abrir(H.vs);
  await quieta();
  salida.cambio = await seguir(ARCO, d, H_OTRA);
  await quieta();
  salida.cambio.final = await evaluar(`document.querySelector(${JSON.stringify(ARCO)}).getAttribute("d")`);
  /* Las fuentes de la marca no se vuelven a pedir ni a pintar: al cambiar la
   * comparada o la cartera, la barra de la marca es el MISMO nodo, nunca se
   * ve «Cargando…» y, al cambiar la comparada, la sección no cambia de alto. */
  const estables = async (desde, hacia) => {
    await abrir(desde);
    await quieta();
    const r = await evaluar(`new Promise((listo) => {
      const sel = "#vista .ficha .fuentes-citadas .serie-apilada.rol-propia .apilada";
      const sec = () => document.querySelector("#vista .ficha .fuentes-citadas");
      const barra = document.querySelector(sel);
      if (!barra) return listo(null);
      const out = { alturas: [], recortes: [], cargando: false, pedidas: [] };
      const pedidasAntes = (window.__pedidas || []).length;
      const obs = new MutationObserver(() => { if (sec() && sec().textContent.includes("Cargando")) out.cargando = true; });
      obs.observe(document.getElementById("vista"), { subtree: true, childList: true, characterData: true });
      location.hash = ${JSON.stringify(hacia)};
      const t0 = performance.now();
      const muestrear = () => {
        out.alturas.push(Math.round(sec().getBoundingClientRect().height));
        out.recortes.push(barra.style.clipPath);
        if (performance.now() - t0 < 1500) return setTimeout(muestrear, 25);
        obs.disconnect();
        out.mismoNodo = document.querySelector(sel) === barra;
        out.pedidas = (window.__pedidas || []).slice(pedidasAntes);
        listo(out);
      };
      muestrear();
    })`);
    await quieta();
    return r;
  };
  salida.fuentesAlCambiarLaComparada = await estables(H.vs, H_OTRA);
  salida.fuentesAlSumarLaCartera = await estables(H.vs, H.cartera);
  /* Un cambio a mitad de otro sigue desde donde iba, no desde el final. */
  await abrir(H.vs);
  await quieta();
  await evaluar(`location.hash = ${JSON.stringify(H_OTRA)}`);
  await esperar(`!!document.querySelector("#vista .ficha.comparando") && !document.querySelector("#vista .ficha[aria-busy]")`);
  await dormir(120);
  salida.interrumpido = await seguir(ARCO, d, H.vs);
  await quieta();
  /* Con cartera, la referencia pasa al promedio de la cartera: la raya del
   * promedio en el reloj va de un promedio al otro. Parte de la ficha sola:
   * comparando con una marca sin cartera, el reloj no dibuja el promedio. */
  const RAYA = "#vista .ficha .indice .card line.prom-raya";
  /* El extremo interior: solo depende del valor (el exterior sigue al borde
   * de la escala, que se corre hacia afuera al comparar). */
  const extremos = `(n) => ["x1", "y1"].map((a) => n.getAttribute(a)).join(",")`;
  await abrir(H.sin);
  await quieta();
  salida.cuna = await seguir(RAYA, extremos, H.cartera);
  await quieta();
  salida.cuna.final = await evaluar(`(${extremos})(document.querySelector(${JSON.stringify(RAYA)}))`);
  /* La cartera: quitar una marca no vuelve a descubrir las fuentes de las demás. */
  await abrir(H.cartera);
  await quieta();
  salida.carteraFuentes = await seguir(`#vista .ficha .c-fuentes .c-fila[data-marca="${marca}"] .apilada`, recorte,
    `#/marca/${marca}${qVs(vs)}&cartera=${encodeURIComponent(cartera[1])}`);
  await quieta();

  /* Cinco cambios seguidos, sin esperar a que termine ninguno. */
  await abrir(H.sin);
  await quieta();
  for (let i = 0; i < 5; i++) {
    await evaluar(`location.hash = ${JSON.stringify(i % 2 === 0 ? H.vs : H.sin)}`);
    await dormir(90);
  }
  salida.seguidos = { quieto: await quieta(), final: await evaluar(`window.__foto()`), hash: await evaluar(`location.hash`),
    enCurso: await evaluar(`({ series: typeof MOVIENDO === "undefined" ? null : MOVIENDO.size,
      cuadro: typeof CUADRO_EN_CURSO === "undefined" ? null : CUADRO_EN_CURSO, animaciones: document.getAnimations().length,
      bandera: document.documentElement.dataset.moviendo || null })`) };

  /* A 390 px, mientras se mueve, sin scroll horizontal. */
  await ancho(390, 844);
  await abrir(H.cartera);
  await esperar(`!!document.querySelector("#vista .ficha .indice .medidor")`);
  const anchos = [];
  for (let i = 0; i < 24; i++) {
    anchos.push(await evaluar(`({ pagina: document.documentElement.scrollWidth, ventana: innerWidth,
      moviendo: !!document.documentElement.dataset.moviendo })`));
    await dormir(40);
  }
  salida.angosta = anchos;
  await quieta();
  await ancho(1280);

  /* El tema: con movimiento cruza los colores; sin él, no. */
  for (const sin of [false, true]) {
    await movimiento(sin);
    await abrir(H.sin);
    await quieta();
    await evaluar(`window.__mov.tema = false`);
    const durante = await evaluar(`(() => { window.temaPanel.elegir("oscuro");
      return { clase: document.documentElement.classList.contains("cambiando-tema"),
        transicion: getComputedStyle(document.body).transitionProperty }; })()`);
    await quieta();
    await dormir(400);
    salida[sin ? "temaSinMov" : "temaConMov"] = { durante, vio: await evaluar(`window.__mov.tema`),
      despues: await evaluar(`document.documentElement.classList.contains("cambiando-tema")`) };
    await evaluar(`window.temaPanel.elegir("sistema")`);
    await dormir(450);
  }
  await movimiento(false);

  if (dirCapturas) salida.capturas = await capturas({ cdp, evaluar, esperar, abrir, ancho, movimiento, H, qVs });

  process.stdout.write(JSON.stringify(salida));
  ws.close();
}

/* ── Las capturas: tres instantes de la aparición y de un cambio ── */
async function capturas({ cdp, evaluar, esperar, abrir, ancho, movimiento, H, qVs }) {
  mkdirSync(dirCapturas, { recursive: true });
  const reloj = await cdp("Page.addScriptToEvaluateOnNewDocument", { source: RELOJ });
  const hechas = [];
  const foto = async (nombre) => {
    const { w, alto, h0 } = await evaluar(`(() => {
      const f = document.querySelector("#vista .ficha .fuentes-citadas");
      const fin = f ? f.getBoundingClientRect().bottom + scrollY + 24 : document.documentElement.scrollHeight;
      return { w: innerWidth, h0: innerHeight, alto: Math.ceil(Math.min(fin, document.documentElement.scrollHeight, 16000)) };
    })()`);
    await cdp("Emulation.setDeviceMetricsOverride", { width: w, height: alto, deviceScaleFactor: 1, mobile: w < 600 });
    await evaluar(`window.scrollTo(0, 0)`);
    await dormir(250);
    const r = await cdp("Page.captureScreenshot", { format: "png", clip: { x: 0, y: 0, width: w, height: alto, scale: 1 } });
    writeFileSync(join(dirCapturas, nombre), Buffer.from(r.result.data, "base64"));
    hechas.push(nombre);
    await cdp("Emulation.setDeviceMetricsOverride", { width: w, height: h0, deviceScaleFactor: 1, mobile: w < 600 });
  };
  /* Cuadros intermedios del índice, para armar una animación. */
  const cuadros = async (base, pasos) => {
    const caja = await evaluar(`(() => { const r = document.querySelector("#vista .ficha .indice").getBoundingClientRect();
      return { x: 0, y: Math.max(0, r.top + scrollY), width: innerWidth, height: Math.min(r.height, 1400) }; })()`);
    for (let i = 0; i < pasos.length; i++) {
      if (pasos[i]) await evaluar(`window.__avanzar(${pasos[i]})`);
      await dormir(60);
      const r = await cdp("Page.captureScreenshot", { format: "png", clip: { ...caja, scale: 1 }, captureBeyondViewport: true });
      const nombre = `${base}-cuadro-${String(i).padStart(2, "0")}.png`;
      writeFileSync(join(dirCapturas, nombre), Buffer.from(r.result.data, "base64"));
      hechas.push(nombre);
    }
  };
  const lista = `(() => { const f = document.querySelector("#vista .ficha");
    return !!f && !f.getAttribute("aria-busy") && !!f.querySelector(".fuentes-citadas .apilada"); })()`;
  const MITAD = 200;
  for (const [w, alto, sufijo] of [[1280, 900, "escritorio"], [390, 844, "movil"]]) {
    await movimiento(false);
    await ancho(w, alto);
    /* Aparición: el reloj de cuadros está detenido hasta que el arnés avanza. */
    await abrir(H.sin);
    await esperar(lista);
    await dormir(300);
    await foto(`1-aparicion-${sufijo}-a-inicio.png`);
    await evaluar(`window.__avanzar(${MITAD})`);
    await foto(`1-aparicion-${sufijo}-b-mitad.png`);
    await evaluar(`window.__avanzar(1000)`);
    await foto(`1-aparicion-${sufijo}-c-final.png`);
    /* Activar la comparación (en sitio, como un clic). */
    await evaluar(`location.hash = ${JSON.stringify(H.vs)}`);
    await esperar(`!!document.querySelector("#vista .ficha.comparando .fuentes-citadas .serie-apilada")`);
    await dormir(300);
    await foto(`2-comparar-${sufijo}-a-inicio.png`);
    await evaluar(`window.__avanzar(${MITAD})`);
    await foto(`2-comparar-${sufijo}-b-mitad.png`);
    await evaluar(`window.__avanzar(1000)`);
    await foto(`2-comparar-${sufijo}-c-final.png`);
    if (sufijo === "escritorio") {
      /* Cuadros del índice al cambiar de marca comparada, cada 50 ms. */
      await evaluar(`location.hash = ${JSON.stringify(`${H.sin.split("?")[0]}${qVs(cartera[0])}`)}`);
      await esperar(`!!document.querySelector("#vista .ficha.comparando") && !document.querySelector("#vista .ficha[aria-busy]")`);
      await dormir(300);
      await cuadros("3-cambio-de-comparada", [0, 50, 50, 50, 50, 50, 50, 50, 50, 50, 50, 50, 50, 400]);
    }
    /* Sin movimiento: lo primero que se ve ya es el final. */
    await movimiento(true);
    await abrir(H.vs);
    await esperar(lista);
    await dormir(300);
    await foto(`4-sin-movimiento-${sufijo}-primer-instante.png`);
  }
  await cdp("Page.removeScriptToEvaluateOnNewDocument", { identifier: reloj.result.identifier });
  await movimiento(false);
  return hechas;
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
