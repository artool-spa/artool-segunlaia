/* Mira el COMPARADOR de la ficha de marca en un navegador de verdad.
 *
 * Lo que solo la pantalla dice: que con `?vs=` cada gráfico tiene su segunda
 * serie, que con `&cartera=` aparecen los cuatro paneles contra el promedio
 * de solo esas marcas, que una `vs` o una marca de cartera inválida se
 * ignoran y salen de la dirección sin romper la ficha, que los controles
 * funcionan con clics (y Atrás vuelve), que no se pide la zona cualitativa
 * de ninguna marca que no sea la de la ficha y que a 390 px no hay scroll
 * horizontal.
 *
 *   node comparador_arnes_panel.mjs <url> <chrome> <marca> <vs> <cartera,separada> <otra-categoria> <vs-cercana> [--capturas dir]
 *
 * `vs-cercana`: una comparada de puntaje casi igual al de la marca, para que
 * sus rótulos en la franja tengan que apartarse (con `vs` quedan lejos).
 *
 * Chrome headless por CDP, sin paquetes de npm. Imprime JSON por stdout;
 * quien asevera es pytest. Con `--capturas` sirve también para fotografiar
 * la ficha contra el servidor local con los datos reales.
 */
import { mkdtempSync, readFileSync, rmSync, existsSync, mkdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const [url, chrome, marca, vs, carteraCsv, otraCategoria, vsCercana] = process.argv.slice(2, 9);
const cartera = carteraCsv.split(",").filter(Boolean);
const iCap = process.argv.indexOf("--capturas");
const dirCapturas = iCap > 0 ? process.argv[iCap + 1] : null;
const ESPERA = Number(process.env.COMPARADOR_ESPERA || 150);

const perfil = perfilTemporal("comparador-panel");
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

/* Lo que se mide de la ficha pintada. */
const MEDIDOR = `(() => {
  const f = document.querySelector("#vista .ficha");
  if (!f) return null;
  const tarjetas = [...f.querySelectorAll(".indice > .card")].map((c) => ({
    titulo: c.querySelector("h3").textContent,
    arcosComparada: c.querySelectorAll(".medidor path.progreso.comparada").length,
    arcosPropia: c.querySelectorAll(".medidor path.progreso:not(.comparada)").length,
    leyendaSeries: c.querySelector(".f-ley-series") ? c.querySelector(".f-ley-series").textContent : null,
    barrasComparadas: c.querySelectorAll(".f-sup.con-otra").length,
    barrasConValor: c.querySelectorAll(".f-sup.con-otra .pista.comparada i.esc.comparada").length,
    barras: [...c.querySelectorAll(".f-sup")].filter((r) => r.querySelector(".pista")).length,
    quienEsQuien: [...c.querySelectorAll(".barras-quien .bq-nom")].map((n) => n.textContent),
    fraseComparacion: c.querySelector(".f-comp") ? c.querySelector(".f-comp").textContent : null,
    /* Alto de la pista de la marca y de la comparada en la primera fila con las dos. */
    altos: (() => { const r = c.querySelector(".f-sup.con-otra"); if (!r) return null;
      const ps = [...r.querySelectorAll(".pista")]; return ps.map((p) => p.getBoundingClientRect().height); })(),
    /* Cada barra: de qué lado del cero está y qué esquinas redondea. */
    esquinas: [...c.querySelectorAll(".f-sup .pista i.esc")].map((i) => ({ izq: parseFloat(i.style.left) < 50, radio: getComputedStyle(i).borderRadius })),
    globoBarra: (() => { const r = c.querySelector(".f-sup.con-otra"); if (!r) return null; r.dispatchEvent(new PointerEvent("pointerenter"));
      const g = c.querySelector(".barras-globo"); const t = [...g.querySelectorAll(".fg-nom")].map((n) => n.textContent);
      r.dispatchEvent(new PointerEvent("pointerleave")); return t; })(),
    franjaComparada: c.querySelectorAll(".franja circle.comparada").length,
    franjaEnCartera: c.querySelectorAll(".franja circle.en-cartera").length,
    ayudas: [...c.querySelectorAll("[data-tip]")].map((n) => n.dataset.tip),
    opacidadCuna: c.querySelector(".medidor line.prom-raya") ? getComputedStyle(c.querySelector(".medidor line.prom-raya")).opacity : null,
    leyendaPromedio: c.querySelector(".f-ley-prom") ? c.querySelector(".f-ley-prom").textContent : null,
    /* El radio de cada arco del reloj: el número que sigue a la «A» de su trazo. */
    radios: [...c.querySelectorAll(".medidor path.pista-m")].map((n) => Number((n.getAttribute("d").match(/A(-?[\\d.]+)/) || [])[1])),
    radioComparada: (() => { const n = c.querySelector(".medidor path.pista-vs"); return n ? Number((n.getAttribute("d").match(/A(-?[\\d.]+)/) || [])[1]) : null; })(),
    rotuloPromedio: [...c.querySelectorAll(".medidor text.prom-etq > tspan")].map((t) => t.textContent),
    diferencia: c.querySelector(".medidor .dif") ? c.querySelector(".medidor .dif").textContent : null,
    rotuloComparada: [...c.querySelectorAll(".medidor text.vs-rot > tspan")].map((t) => t.textContent),
    nombrePropia: c.querySelector(".medidor .propia-nom") ? c.querySelector(".medidor .propia-nom").textContent : null,
    rotulosFranja: [...c.querySelectorAll(".franja text.franja-rot")].map((t) => {
      const b = t.getBoundingClientRect();
      return { t: t.textContent, x0: b.left, x1: b.right, y0: b.top, y1: b.bottom };
    }),
    /* Las rayitas de los rótulos, en el mismo orden (marca, comparada). */
    rayasFranja: [...c.querySelectorAll(".franja line.franja-raya")].map((l) => {
      const b = l.getBoundingClientRect();
      return { x: (b.left + b.right) / 2, y0: b.top, y1: b.bottom };
    }),
  }));
  const radar = f.querySelector("svg.arana");
  const series = radar ? [...radar.querySelectorAll("g.arana-serie")].map((g) => g.getAttribute("class")) : [];
  const cart = f.querySelector(".cartera");
  return {
    clase: f.className,
    hash: location.hash,
    tarjetas,
    radarSeries: series,
    radarGlobo: (() => {
      const svg = f.querySelector("svg.arana");
      if (!svg) return null;
      const g = f.querySelector(".arana-globo");
      const out = { titulos: svg.querySelectorAll("title").length, ejes: [] };
      svg.querySelectorAll("polygon.arana-golpe").forEach((c) => {
        c.dispatchEvent(new PointerEvent("pointerenter"));
        out.ejes.push({ visible: !g.hidden, texto: g.textContent, tit: (g.querySelector(".fg-tit") || {}).textContent || null,
          nombres: [...g.querySelectorAll(".fg-nom")].map((n) => n.textContent),
          resalte: svg.querySelector(".arana-eje-resalte").style.display !== "none" });
        c.dispatchEvent(new PointerEvent("pointerleave"));
      });
      out.ocultoAlSalir = g.hidden;
      return out;
    })(),
    radarTabla: [...f.querySelectorAll(".arana-tabla thead th")].map((t) => t.textContent),
    fuentesSeries: [...f.querySelectorAll(".fuentes-citadas .serie-apilada .quien")].map((n) => n.textContent),
    fuentesPlataformaComparada: f.querySelectorAll(".fuentes-citadas .psup-grupo .psup-linea.rol-comparada").length,
    /* «Por plataforma» comparando: cada grupo con la plataforma a la izquierda y una línea por marca. */
    fuentesGrupos: [...f.querySelectorAll(".fuentes-citadas .psup-grupo")].map((g) => ({
      plat: g.querySelector(".plat").textContent,
      lineas: [...g.querySelectorAll(".psup-linea")].map((l) => ({ quien: l.querySelector(".quien").textContent,
        barra: !!l.querySelector(".apilada"), sin: (l.querySelector(".sin") || {}).textContent || null })),
    })),
    controles: f.querySelector(".comparar") ? f.querySelector(".comparar").textContent : null,
    interruptores: [...f.querySelectorAll(".comparar .f-toggle")].map((b) => ({ t: b.textContent, on: b.getAttribute("aria-pressed") })),
    cartera: cart ? {
      chips: [...cart.querySelectorAll(".c-chip")].map((n) => n.dataset.marca),
      bajada: cart.querySelector(".sec-cab p") ? cart.querySelector(".sec-cab p").textContent : null,
      paneles: [...cart.querySelectorAll(".c-panel")].map((p) => ({
        titulo: p.querySelector("h3").textContent,
        filas: [...p.querySelectorAll(".c-fila[data-marca]")].map((r) => ({ marca: r.dataset.marca, v: r.querySelector(".v").textContent, clase: r.className,
          fondo: r.querySelector("i.c-barra") ? getComputedStyle(r.querySelector("i.c-barra")).backgroundColor : null })),
        promedio: p.querySelector(".c-prom-linea .c-prom-v b") ? p.querySelector(".c-prom-linea .c-prom-v b").textContent : null,
        rayasDePromedio: p.querySelectorAll(".c-prom-linea").length,
        rotuloPromedio: p.querySelector(".c-prom-rot") ? p.querySelector(".c-prom-rot").textContent : null,
        /* Dónde cae la raya sobre las pistas (0 a 100) contra lo que pide el promedio. */
        rayaSobrePista: (() => {
          const l = p.querySelector(".c-prom-linea"), q = p.querySelector(".c-fila .pista");
          if (!l || !q) return null;
          const a = l.getBoundingClientRect(), b = q.getBoundingClientRect();
          return { medido: ((a.left - b.left) / b.width) * 100, pedido: Number(l.dataset.prom),
            cruza: a.top < b.top && l.getBoundingClientRect().bottom >= p.querySelectorAll(".c-fila .pista")[p.querySelectorAll(".c-fila .pista").length - 1].getBoundingClientRect().bottom };
        })(),
        nombres: [...p.querySelectorAll(".c-fila[data-marca]")].map((r) => ({ marca: r.dataset.marca, color: getComputedStyle(r.querySelector(".nom")).color,
          barra: r.querySelector("i.c-barra") ? getComputedStyle(r.querySelector("i.c-barra")).backgroundColor : null })),
        promedioFuentes: p.querySelector(".c-promedio .v") ? p.querySelector(".c-promedio .v").textContent : null,
        /* Qué parte del ancho de la fila ocupa la pista de la primera marca. */
        pistaSobreFila: (() => {
          const f = p.querySelector(".c-fila[data-marca]");
          const q = f && f.querySelector(":scope > .pista, :scope > .apilada");
          return q ? q.getBoundingClientRect().width / f.getBoundingClientRect().width : null;
        })(),
      })),
    } : null,
    texto: f.textContent,
    ancho: { pagina: document.documentElement.scrollWidth, ventana: window.innerWidth },
    /* Todo color pintado en la ficha (texto, relleno, trazo, fondo, borde)
     * con tono morado: entre 255° y 295°, saturado. Los tipos de fuente
     * «Wikipedia» (≈ 245°) y «Directorios» (≈ 313°) quedan fuera del rango,
     * y los logos y monogramas, que llevan el color de su marca, no se miran. */
    morados: (() => {
      const rgb = (c) => {
        const n = (c.match(/-?[\\d.]+/g) || []).map(Number);
        if (!n.length) return null;
        const [r, g, b, a = 1] = c.startsWith("color(") ? [n[0] * 255, n[1] * 255, n[2] * 255, n[3]] : n;
        return a === 0 ? null : [r / 255, g / 255, b / 255];
      };
      const tono = ([r, g, b]) => {
        const mx = Math.max(r, g, b), mn = Math.min(r, g, b), d = mx - mn;
        if (!d) return { h: 0, s: 0 };
        const h = mx === r ? ((g - b) / d) % 6 : mx === g ? (b - r) / d + 2 : (r - g) / d + 4;
        return { h: (h * 60 + 360) % 360, s: d / (1 - Math.abs(mx + mn - 1)) };
      };
      const out = [];
      f.querySelectorAll("*").forEach((n) => {
        if (!n.getClientRects().length) return;
        /* El monograma de una marca sin logo lleva el color de esa marca: no es una serie. */
        if (n.closest(".monograma, .f-logo")) return;
        const cs = getComputedStyle(n);
        for (const k of ["color", "fill", "stroke", "backgroundColor", "borderTopColor"]) {
          const c = cs[k];
          if (!c || c === "none" || !/rgb|color\\(/.test(c)) continue;
          const v = rgb(c);
          if (!v) continue;
          const { h, s } = tono(v);
          if (h >= 255 && h <= 295 && s > 0.35) out.push(n.tagName.toLowerCase() + "." + String(n.getAttribute("class") || "").replace(/ /g, ".") + " " + k + "=" + c);
        }
      });
      return out.slice(0, 20);
    })(),
    /* Los dos arcos del primer reloj: color y opacidad del trazo. */
    arcos: (() => {
      const m = f.querySelector(".indice .medidor");
      const a = (sel) => { const n = m && m.querySelector(sel); return n ? { trazo: getComputedStyle(n).stroke, opacidad: getComputedStyle(n).strokeOpacity } : null; };
      return { propia: a("path.progreso:not(.comparada)"), comparada: a("path.progreso.comparada") };
    })(),
  };
})()`;

const DESBORDES = `(() => {
  const f = document.querySelector("#vista .ficha");
  if (!f) return [];
  const w = window.innerWidth;
  const dentroDeScroll = (n) => {
    for (let p = n.parentElement; p && p !== f; p = p.parentElement) {
      const o = getComputedStyle(p).overflowX;
      if (o === "auto" || o === "scroll" || o === "hidden") return true;
    }
    return false;
  };
  return [...f.querySelectorAll("*")].filter((n) => {
    if (n.closest("svg") && n.tagName !== "svg") return false;
    const r = n.getBoundingClientRect();
    return r.width > 0 && r.right > w + 1 && !dentroDeScroll(n);
  }).slice(0, 5).map((n) => n.tagName + "." + n.className);
})()`;

/* Antes de cargar la página: anota cada dirección que el front pide. */
const ESPIA = `(() => {
  window.__pedidas = [];
  const f = window.fetch;
  window.fetch = (...a) => { window.__pedidas.push(String(a[0])); return f(...a); };
})();`;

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
    /* Sin resultado: la evaluación quedó a medio camino de una navegación
     * (un Atrás que sale del documento). Es un dato, no una caída. */
    return r.result?.result?.value ?? null;
  };
  await cdp("Page.enable");
  await cdp("Runtime.enable");
  await cdp("Page.addScriptToEvaluateOnNewDocument", { source: ESPIA });

  const esperar = async (expr, veces = ESPERA) => {
    for (let i = 0; i < veces; i++) {
      if (await evaluar(expr)) return true;
      await dormir(200);
    }
    return false;
  };
  /* Lista la ficha: las fuentes (que llegan aparte) y, con cartera, su panel de fuentes. */
  const LISTA = `(() => {
    const f = document.querySelector("#vista .ficha");
    if (!f || f.getAttribute("aria-busy")) return false;
    /* Las series terminaron de moverse. */
    if (document.documentElement.dataset.moviendo) return false;
    if (!f.querySelector(".fuentes-citadas .apilada, .fuentes-citadas .f-vacio, .fuentes-citadas .aviso")) return false;
    if (f.querySelector(".cartera") && f.querySelector(".c-fuentes .nota.tenue")) return false;
    return true;
  })()`;
  /* Un documento LIMPIO por dirección: pasar de `#/a` a `#/b` en el mismo
   * documento no recarga nada y probaría el cambio en sitio, no el enlace
   * pegado (que es lo que se comparte). */
  const abrir = async (hash) => {
    cargada = false;
    await cdp("Page.navigate", { url: "about:blank" });
    for (let i = 0; i < 100 && !cargada; i++) await dormir(30);
    cargada = false;
    await cdp("Page.navigate", { url: `${url}${hash}` });
    for (let i = 0; i < 200 && !cargada; i++) await dormir(50);
    await esperar(LISTA);
    await dormir(400);
  };
  const ancho = async (w, alto = 900, tema = "claro") => {
    await cdp("Emulation.setDeviceMetricsOverride", { width: w, height: alto, deviceScaleFactor: 1, mobile: w < 600 });
    await evaluar(`window.temaPanel && window.temaPanel.elegir(${JSON.stringify(tema)})`);
    await dormir(250);
  };
  const medir = async () => ({ ...(await evaluar(MEDIDOR)), desbordes: await evaluar(DESBORDES),
    pedidas: await evaluar(`window.__pedidas || []`) });
  const captura = async (nombre) => {
    if (!dirCapturas) return;
    mkdirSync(dirCapturas, { recursive: true });
    /* Hasta el final de las fuentes citadas: lo que el comparador toca. Se
     * agranda la ventana a esa altura y se fotografía sin desplazar: con
     * `captureBeyondViewport` Chrome componía mal las páginas largas. */
    const { w, alto, h0 } = await evaluar(`(() => {
      const f = document.querySelector("#vista .ficha .fuentes-citadas");
      const fin = f ? f.getBoundingClientRect().bottom + scrollY + 24 : document.documentElement.scrollHeight;
      return { w: innerWidth, h0: innerHeight, alto: Math.ceil(Math.min(fin, document.documentElement.scrollHeight, 16000)) };
    })()`);
    await cdp("Emulation.setDeviceMetricsOverride", { width: w, height: alto, deviceScaleFactor: 1, mobile: w < 600 });
    await evaluar(`window.scrollTo(0, 0)`);
    await dormir(400);
    const r = await cdp("Page.captureScreenshot", { format: "png", clip: { x: 0, y: 0, width: w, height: alto, scale: 1 } });
    writeFileSync(join(dirCapturas, nombre), Buffer.from(r.result.data, "base64"));
    await cdp("Emulation.setDeviceMetricsOverride", { width: w, height: h0, deviceScaleFactor: 1, mobile: w < 600 });
    await dormir(150);
  };
  /* Las cuatro capturas de un estado: escritorio y teléfono, claro y oscuro. */
  const cuatro = async (hash, base) => {
    const out = {};
    for (const [w, h, sufijo] of [[1280, 900, "escritorio"], [390, 844, "movil"]]) {
      await ancho(w, h, "claro");
      await abrir(hash);
      out[sufijo] = await medir();
      await captura(`${base}-${sufijo}-claro.png`);
      await ancho(w, h, "oscuro");
      out[`${sufijo}Oscuro`] = { desbordes: await evaluar(DESBORDES), ancho: await evaluar(`({ pagina: document.documentElement.scrollWidth, ventana: window.innerWidth })`) };
      await captura(`${base}-${sufijo}-oscuro.png`);
    }
    await ancho(1280, 900, "claro");
    return out;
  };

  const salida = {};
  const qVs = `?vs=${encodeURIComponent(vs)}`;
  const qCartera = `${qVs}&cartera=${cartera.map(encodeURIComponent).join(",")}`;
  salida.sinComparar = await cuatro(`#/marca/${marca}`, "1-ficha-sin-comparar");
  salida.conVs = await cuatro(`#/marca/${marca}${qVs}`, "2-comparacion-vs");
  salida.conCartera = await cuatro(`#/marca/${marca}${qCartera}`, "3-cartera");
  /* Una comparada casi empatada con la marca: sus rótulos chocarían. */
  salida.vsCercana = {};
  for (const [w, h, sufijo] of [[1280, 900, "escritorio"], [390, 844, "movil"]]) {
    await ancho(w, h);
    await abrir(`#/marca/${marca}?vs=${encodeURIComponent(vsCercana)}`);
    salida.vsCercana[sufijo] = await medir();
  }
  await ancho(1280, 900);

  /* Lo inválido se ignora sin romper la ficha, y sale de la dirección. */
  await ancho(1280);
  salida.invalidas = {};
  for (const [clave, hash] of [
    ["vsNoExiste", `#/marca/${marca}?vs=no-existe-esta-marca`],
    ["vsOtraCategoria", `#/marca/${marca}?vs=${encodeURIComponent(otraCategoria)}`],
    ["vsLaMisma", `#/marca/${marca}?vs=${encodeURIComponent(marca)}`],
    ["carteraSinVs", `#/marca/${marca}?cartera=${cartera.map(encodeURIComponent).join(",")}`],
    ["carteraMezclada", `#/marca/${marca}${qVs}&cartera=${[cartera[0], "no-existe-esta-marca", otraCategoria].map(encodeURIComponent).join(",")}`],
  ]) {
    await abrir(hash);
    salida.invalidas[clave] = await medir();
  }

  /* Con clics: comparar, armar la cartera, quitar una marca y volver atrás. */
  await abrir(`#/marca/${marca}`);
  await evaluar(`document.querySelector(".comparar .f-toggle")?.click()`);
  await esperar(`!!document.querySelector("#elegir-cuerpo .op-marca")`);
  salida.clics = { modalAbierto: await evaluar(`document.getElementById("elegir-marca").open`),
    opciones: await evaluar(`[...document.querySelectorAll("#elegir-cuerpo .op-marca")].map((b) => b.dataset.marca)`),
    textoModal: await evaluar(`document.getElementById("elegir-marca").textContent`),
    propia: await evaluar(`(() => { const l = document.querySelector('#elegir-cuerpo .op-marca[data-marca=${JSON.stringify(marca)}]');
      return l ? { marcada: l.caja.checked, apagada: l.caja.disabled } : null; })()`),
    base: await evaluar(`(() => { const b = document.getElementById("elegir-base"); return b && !b.hidden ? (b.querySelector(".nom") || {}).textContent : null; })()`) };
  /* El diálogo es uno solo: se marca la comparada y se aplica. */
  await evaluar(`document.querySelector('#elegir-cuerpo .op-marca[data-marca=${JSON.stringify(vs)}] input')?.click()`);
  await evaluar(`document.querySelector("#elegir-pie .aplicar")?.click()`);
  await esperar(`!!document.querySelector("#vista .ficha.comparando")`);
  await esperar(LISTA);
  salida.clics.trasElegir = await medir();
  salida.clics.modalCerrado = await evaluar(`!document.getElementById("elegir-marca").open`);
  await evaluar(`[...document.querySelectorAll(".comparar .f-toggle")].pop()?.click()`);
  await esperar(`!!document.querySelector("#elegir-cuerpo input[type=checkbox]")`);
  await evaluar(`(() => { for (const id of ${JSON.stringify(cartera)}) {
    const c = document.querySelector('#elegir-cuerpo .op-marca[data-marca="' + id + '"] input');
    if (c && !c.checked) c.click(); } })()`);
  salida.clics.contador = await evaluar(`document.getElementById("elegir-pie").textContent`);
  salida.clics.textoModalCartera = await evaluar(`document.getElementById("elegir-marca").textContent`);
  await evaluar(`document.querySelector("#elegir-pie .aplicar")?.click()`);
  await esperar(`!!document.querySelector("#vista .ficha .cartera")`);
  await esperar(LISTA);
  await dormir(900);
  salida.clics.trasCartera = await medir();
  await evaluar(`document.querySelector('.cartera .c-chip[data-marca=${JSON.stringify(cartera[0])}] .quitar')?.click()`);
  await esperar(`!document.querySelector('.cartera .c-chip[data-marca=${JSON.stringify(cartera[0])}]')`);
  await esperar(LISTA);
  await dormir(900);
  salida.clics.trasQuitar = await medir();
  await evaluar(`history.back()`);
  await esperar(`!!document.querySelector('.cartera .c-chip[data-marca=${JSON.stringify(cartera[0])}]')`);
  await esperar(LISTA);
  await dormir(900);
  salida.clics.trasAtras = await medir();
  /* Resaltar una marca de la cartera la destaca en los cuatro paneles. */
  salida.clics.resaltado = await evaluar(`(() => {
    const fila = document.querySelector('.cartera .c-fila[data-marca=${JSON.stringify(vs)}]');
    if (!fila) return { resaltada: null, filas: 0, apagadas: [] };
    fila.dispatchEvent(new PointerEvent("pointerover", { bubbles: true }));
    const sec = document.querySelector(".cartera");
    if (!sec) return { resaltada: null, filas: 0, apagadas: [] };
    return { resaltada: sec.dataset.resaltada || null,
      filas: document.querySelectorAll('.cartera .c-fila.resaltada').length,
      apagadas: [...document.querySelectorAll('.cartera .c-fila[data-marca]:not(.resaltada)')].map((n) => getComputedStyle(n).opacity) };
  })()`);

  process.stdout.write(JSON.stringify(salida));
  ws.close();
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
