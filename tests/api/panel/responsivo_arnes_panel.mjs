/* El panel MIRADO a seis anchos de pantalla (360, 390, 700, 768, 1024 y 1366 px).
 *
 * Chrome headless por CDP, sin paquetes de npm, contra el servidor real del
 * panel con el store de ejemplo; las respuestas de la IA las contesta
 * `respuestas_stub.mjs` en la red. Por cada ancho recorre la portada, el
 * rubro, la ficha (con su zona cualitativa), las respuestas y el login, y lee
 * lo que importa del diseño responsivo: que nada se salga por los lados, la
 * cabecera (logo dentro de la pantalla, menú o enlaces), los rankings
 * deslizables, la franja, la letra de los gráficos y la ficha plegada.
 * Imprime JSON por stdout; quien asevera es `test_responsivo_pintado.py`.
 *
 *   node responsivo_arnes_panel.mjs <url-del-panel> <chrome> <marca> <rubro> [--capturas <dir>]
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
/* 700: la tableta angosta, donde la cabecera ya va con menú. */
export const ANCHOS = [360, 390, 700, 768, 1024, 1366];

const perfil = perfilTemporal("responsivo-panel");
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=1366,900", "--remote-debugging-port=0", `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] });
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

/* Lo que se sale por los lados: el ancho del documento y los elementos visibles
 * cuyo borde pasa el de la pantalla, salvo los que recorta un ancestro que se
 * desliza o recorta (un carril, una pista): esos están ahí a propósito. */
const DESBORDE = `(() => {
  const W = window.innerWidth, fuera = [];
  const recortado = (n) => {
    for (let p = n.parentElement; p && p !== document.body; p = p.parentElement) {
      const o = getComputedStyle(p).overflowX;
      if (o !== "visible") return true;
    }
    return false;
  };
  for (const n of document.querySelectorAll("body *")) {
    const r = n.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    const cs = getComputedStyle(n);
    if (cs.visibility === "hidden" || cs.position === "fixed" && n.id === "precarga") continue;
    if ((r.right > W + 1 || r.left < -1) && !recortado(n)) {
      fuera.push((n.id ? "#" + n.id : n.tagName.toLowerCase() + "." + String(n.className && n.className.baseVal !== undefined ? n.className.baseVal : n.className).split(" ").join(".")) +
        " " + Math.round(r.left) + "→" + Math.round(r.right));
    }
  }
  return { sobra: document.documentElement.scrollWidth - W, fuera: fuera.slice(0, 12) };
})()`;

const CABECERA = `(() => {
  const c = document.querySelector(".cabecera"), W = window.innerWidth;
  const logo = document.getElementById("sia-logo").getBoundingClientRect();
  const ve = (s) => { const n = c.querySelector(s); if (!n) return false; const r = n.getBoundingClientRect(); return r.width > 0 && getComputedStyle(n).display !== "none" && !n.closest(".sia-menu"); };
  const piezas = [...c.querySelectorAll(":scope > *")].filter((n) => { const r = n.getBoundingClientRect(); return r.width > 0 && getComputedStyle(n).display !== "none"; })
    .map((n) => { const r = n.getBoundingClientRect(); return { l: r.left, r: r.right, t: r.top, b: r.bottom }; });
  return { logo: { l: logo.left, r: logo.right }, W, menu: ve(".sia-menu-btn"), historia: ve(".sia-historia"), metodologia: ve(".sia-metodologia"),
    alto: Math.round(c.getBoundingClientRect().height), piezasDentro: piezas.every((p) => p.l >= -1 && p.r <= W + 1) };
})()`;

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
  const esperar = async (expr, ms = 40000) => {
    const fin = Date.now() + ms;
    while (Date.now() < fin) { if (await evaluar(`!!(${expr})`).catch(() => false)) return true; await dormir(80); }
    return false;
  };
  const ancho = async (w) => {
    await cdp("Emulation.setDeviceMetricsOverride", { width: w, height: 900, deviceScaleFactor: 1, mobile: w < 600 });
    await cdp("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: "light" }, { name: "prefers-reduced-motion", value: "reduce" }] });
    await dormir(150);
  };
  const ir = async (hash, listo) => {
    await cdp("Page.navigate", { url: "about:blank" });
    await dormir(100);
    await cdp("Page.navigate", { url: `${url}${hash}` });
    const ok = await esperar(listo);
    for (let i = 0; i < 40 && await evaluar(`!!document.querySelector("#precarga.on")`); i++) await dormir(100);
    await dormir(400);
    return ok;
  };
  const captura = async (nombre, pagina = true) => {
    if (!dirCapturas) return;
    await evaluar("window.scrollTo(0, 0)");
    await dormir(250);
    const alto = pagina ? await evaluar("document.documentElement.scrollHeight") : 900;
    const s = await cdp("Page.captureScreenshot", { format: "png", captureBeyondViewport: pagina,
      clip: { x: 0, y: 0, width: await evaluar("window.innerWidth"), height: Math.min(alto, 15000), scale: 1 } });
    writeFileSync(join(dirCapturas, `${nombre}.png`), Buffer.from(s.result.data, "base64"));
  };

  /* Un tramo de la página, desde el borde de arriba de `sel` y hasta `alto` px. */
  const capturaDe = async (nombre, sel, alto) => {
    if (!dirCapturas) return;
    const y = await evaluar(`(() => { const n = document.querySelector(${JSON.stringify(sel)}); if (!n) return null;
      return Math.max(0, n.getBoundingClientRect().top + window.scrollY - 8); })()`);
    if (y === null) return;
    const total = await evaluar("document.documentElement.scrollHeight");
    const s = await cdp("Page.captureScreenshot", { format: "png", captureBeyondViewport: true,
      clip: { x: 0, y, width: await evaluar("window.innerWidth"), height: Math.min(alto, total - y), scale: 1 } });
    writeFileSync(join(dirCapturas, `${nombre}.png`), Buffer.from(s.result.data, "base64"));
  };

  await cdp("Page.enable");
  await cdp("Runtime.enable");
  const d = await (await fetch(`${url.replace(/\/panel$/, "")}/api/marca/${marca}`, { headers: { Authorization: "Bearer x" } })).json();
  responder = await instalar(cdp, { bid: marca, nombre: d.nombre, category_id: d.category_id, categoria: d.categoria, rubro: d.categoria.nombre.toLowerCase() },
    { artool: true, pedidos: [] });

  /* El aviso de cookies se contesta una vez (queda en el perfil): si no, tapa la mitad de cada captura. */
  await ancho(1366);
  await ir("#/categorias", "document.querySelector('[data-ck=rechazar]') || document.querySelector('#vista .cg-fila')");
  await evaluar(`(() => { const b = document.querySelector("[data-ck=rechazar]"); if (b) b.click(); })()`);

  const salida = { anchos: {} };
  for (const w of ANCHOS) {
    await ancho(w);
    const v = {};

    v.portadaLista = await ir("#/categorias", "document.querySelector('#vista .cg-fila')");
    v.portada = { desborde: await evaluar(DESBORDE), cabecera: await evaluar(CABECERA) };
    await captura(`portada-${w}`);

    v.rubroListo = await ir(`#/categoria/${rubro}`, "document.querySelector('#vista .cg-rk-lista')");
    await dormir(300);
    v.rubro = {
      desborde: await evaluar(DESBORDE), cabecera: await evaluar(CABECERA),
      ...(await evaluar(`(() => {
        const l = document.querySelector("#vista .cg-rk-lista");
        const inp = document.querySelector("#vista .cg-foco-buscar");
        return { flujo: getComputedStyle(l).gridAutoFlow, desliza: document.querySelectorAll("#vista .cg-desliza-rk").length,
          buscador: inp.placeholder, letraBuscador: parseFloat(getComputedStyle(inp).fontSize) };
      })()`)),
    };
    await captura(`rubro-${w}`);

    v.fichaLista = await ir(`#/marca/${marca}`, "document.querySelector('#vista .ficha .cq-datos')");
    await dormir(500);
    v.ficha = {
      desborde: await evaluar(DESBORDE), cabecera: await evaluar(CABECERA),
      ...(await evaluar(`(() => {
        const f = document.querySelector("#vista .ficha");
        const vistos = (s) => [...f.querySelectorAll(s)].filter((n) => n.getClientRects().length && getComputedStyle(n).display !== "none").length;
        /* La letra más chica de los gráficos, en pixeles de pantalla. */
        let minima = Infinity;
        for (const t of f.querySelectorAll("svg text")) {
          if (!t.getClientRects().length || !t.textContent.trim()) continue;
          const m = t.getScreenCTM(); if (!m) continue;
          const px = parseFloat(getComputedStyle(t).fontSize) * Math.hypot(m.a, m.b);
          if (px < minima) minima = px;
        }
        const zoom = (f.querySelector(".franja .cg-zoom-nivel") || {}).textContent || null;
        return {
          zoom, letraMinima: Math.round(minima * 100) / 100,
          /* Palabras de los títulos de la cabecera del índice partidas a mitad de palabra (una palabra en dos líneas). */
          titulosPartidos: (() => {
            const malas = [];
            for (const h of f.querySelectorAll(".indice .card .cg-zona-cab h3")) {
              const nodo = h.firstChild; if (!nodo || nodo.nodeType !== 3) continue;
              const texto = nodo.textContent;
              for (const m of texto.matchAll(/\\S+/g)) {
                const r = document.createRange(); r.setStart(nodo, m.index); r.setEnd(nodo, m.index + m[0].length);
                if (r.getClientRects().length > 1) malas.push(m[0]);
              }
            }
            return malas;
          })(),
          verRespuestas: vistos(".cq-ver-resps"), respuestasAbiertas: vistos(".cq-resps"), datos: f.querySelectorAll(".cq-dato").length,
          pistasCualitativa: f.querySelectorAll(".cq-fila + .cg-desliza, .cq-citas-caja > .cg-desliza, .cq-coinc-caja > .cg-desliza, .cq-canales-caja > .cg-desliza").length,
          flechasCitas: (() => { const x = f.querySelector(".cq-citas-caja .cq-flechas"); return !!x && !x.hidden && getComputedStyle(x).display !== "none"; })(),
          lentes: [...f.querySelectorAll(".cq-lentes-seg .cg-seg-op")].map((b) => b.getAttribute("aria-pressed")),
          /* Atributos y defectos con puntos: filas, puntos que se ven, desborde y parada de Tab por fila. */
          filasDePuntos: f.querySelectorAll(".cq-pt-fila").length,
          puntosVisibles: vistos(".cq-pt"), puntosTotales: f.querySelectorAll(".cq-pt").length,
          paradasPorFila: [...f.querySelectorAll(".cq-pt-fila")].map((fl) => [...fl.querySelectorAll(".cq-pt")].filter((b) => b.tabIndex === 0).length),
          desbordePuntos: (() => { const c = f.querySelector(".cq-pt-bal"); const ancho = document.documentElement.clientWidth;
            return !!c && ([...c.querySelectorAll(".cq-pt")].some((b) => { const r = b.getBoundingClientRect(); return r.left < 0 || r.right > ancho; }) || c.scrollWidth > c.clientWidth + 1); })(),
          /* Cuántas columnas usa el índice (tarjetas por fila). */
          columnasIndice: new Set([...f.querySelectorAll(".indice > .card")].map((c) => Math.round(c.getBoundingClientRect().top))).size
            ? f.querySelectorAll(".indice > .card").length / new Set([...f.querySelectorAll(".indice > .card")].map((c) => Math.round(c.getBoundingClientRect().top))).size : 0,
        };
      })()`)),
    };
    await captura(`ficha-${w}`);
    /* La zona cualitativa por partes, para mirarla de cerca. */
    await capturaDe(`ficha-${w}-indice`, "#vista .ficha .indice", 1400);
    await capturaDe(`ficha-${w}-describen`, "#vista .ficha .cq-describe", 1500);
    await capturaDe(`ficha-${w}-atributos`, "#vista .ficha .cq-balanza", 1300);
    /* Un punto elegido: en el teléfono su cita flota sobre el gráfico con una X; en los demás anchos queda debajo, sin X. */
    v.citaDePunto = await evaluar(`(() => {
      const f = document.querySelector("#vista .ficha");
      const ind = () => { const n = f.querySelector(".cq-balanza > .cg-instruccion"); return !!n && n.getClientRects().length > 0 && getComputedStyle(n).display !== "none"; };
      const indicacionAntes = ind();
      const b = f.querySelector(".cq-pt-fila .cq-pt"); b.scrollIntoView({ block: "center" }); b.click();
      const ra = f.querySelector(".cq-det-ranura"), tj = ra.querySelector(".cq-bal-det"), g = f.querySelector(".cq-pt-bal").getBoundingClientRect();
      const r = ra.getBoundingClientRect(), x = ra.querySelector(".cq-det-cerrar");
      const xr = x ? x.getBoundingClientRect() : { width: 0, right: 0, top: 0, left: 0 };
      return { indicacionAntes, indicacionDespues: ind(), posicion: getComputedStyle(ra).position, visible: !ra.hidden && r.height > 0,
        dentroDeLaPantalla: r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight,
        sobreElGrafico: r.top < g.bottom && r.bottom > g.top && r.left < g.right && r.right > g.left,
        debajoDelGrafico: r.top >= g.bottom - 1,
        xVisible: !!x && getComputedStyle(x).display !== "none" && xr.width > 0, xEnLaEsquina: xr.right <= r.right + 1 && xr.top >= r.top - 1 && xr.left > r.left + r.width / 2,
        xAncho: Math.round(xr.width), focoEnLaTarjeta: document.activeElement === tj, etiquetaX: x ? x.getAttribute("aria-label") : null };
    })()`);
    if (dirCapturas) { const s = await cdp("Page.captureScreenshot", { format: "png" }); writeFileSync(join(dirCapturas, `atributos-punto-${w}.png`), Buffer.from(s.result.data, "base64")); }
    /* Escape (solo en el teléfono) y la X cierran la tarjeta y devuelven el foco al punto. */
    v.cierreDePunto = await evaluar(`(async () => {
      const f = document.querySelector("#vista .ficha");
      const ra = () => f.querySelector(".cq-det-ranura"), marcados = () => f.querySelectorAll(".cq-pt[aria-pressed=true]").length;
      const punto = () => f.querySelector(".cq-pt-fila .cq-pt");
      const o = {};
      const xb = ra().querySelector(".cq-det-cerrar"); if (xb) xb.click();
      o.cerradaConX = ra().hidden; o.marcadosTrasX = marcados(); o.focoVuelveTrasX = document.activeElement === punto();
      punto().click();
      f.querySelector(".cq-balanza").dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
      o.cerradaConEscape = ra().hidden; o.marcadosTrasEscape = marcados(); o.focoVuelveTrasEscape = document.activeElement === punto();
      return o; })()`);
    await capturaDe(`ficha-${w}-ficha-ia`, "#vista .ficha .cq-ficha", 2200);

    /* Una cita abre la respuesta completa: el diálogo, centrado y dentro de la pantalla. */
    await evaluar(`(() => { const b = document.querySelector("#vista .ficha .cita-btn"); if (!b) return; b.scrollIntoView({ block: "center" }); b.click(); })()`);
    await esperar("document.getElementById('respuesta-completa').open");
    await dormir(400);
    v.dialogo = await evaluar(`(() => { const r = document.getElementById("respuesta-completa").getBoundingClientRect();
      return { l: r.left, r: r.right, t: r.top, b: r.bottom, W: innerWidth, H: innerHeight }; })()`);
    if (dirCapturas) {
      const s = await cdp("Page.captureScreenshot", { format: "png" });
      writeFileSync(join(dirCapturas, `dialogo-${w}.png`), Buffer.from(s.result.data, "base64"));
    }
    await evaluar(`document.getElementById("resp-cerrar").click()`);
    await dormir(200);
    v.respuestasListas = await ir(`#/marca/${marca}/respuestas`, "document.querySelector('#vista .rsp-tarjeta, #vista .rsp-vacio')");
    v.respuestas = { desborde: await evaluar(DESBORDE), cabecera: await evaluar(CABECERA) };
    await captura(`respuestas-${w}`);

    /* El login: el mismo recuadro que ve quien no entró, sobre la página. */
    await evaluar(`(() => { const l = document.getElementById("login"); l.hidden = false;
      document.getElementById("login-msg").textContent = "Ingresa con tu cuenta de Google."; })()`);
    await dormir(200);
    v.login = { desborde: await evaluar(DESBORDE), caja: await evaluar(`(() => { const r = document.querySelector("#login .caja-login").getBoundingClientRect(); return { l: r.left, r: r.right, W: innerWidth }; })()`) };
    await captura(`login-${w}`, false);

    salida.anchos[w] = v;
  }
  salida.errores = errores;
  console.log(JSON.stringify(salida));
}

main().catch((e) => { console.error(e && e.stack || e); process.exitCode = 1; })
  .finally(() => { try { proc.kill(); } catch { /* ya cerró */ } setTimeout(() => { try { rmSync(perfil, { recursive: true, force: true }); } catch { /* nada */ } process.exit(); }, 300); });
