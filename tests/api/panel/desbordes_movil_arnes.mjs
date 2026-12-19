/* Desbordes de texto en el teléfono, MIRADOS en Chrome.
 *
 * Para cada ancho (320, 390 y 430 px) abre el rubro, elige la marca sin
 * menciones y mide el resumen flotante; después abre su ficha y mide la
 * cabecera oscura de cada tarjeta sin puesto. Devuelve por stdout un JSON
 * con cajas de texto y cajas de columna; quien asevera es
 * `test_desbordes_movil.py`.
 *
 *   node desbordes_movil_arnes.mjs <url-del-panel> <chrome> <marca> <rubro> [--capturas <dir>]
 */
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const [url, chrome, marca, rubro] = process.argv.slice(2, 6);
const iCap = process.argv.indexOf("--capturas");
const dirCapturas = iCap > 0 ? process.argv[iCap + 1] : null;
const ANCHOS = [320, 390, 430];

const perfil = perfilTemporal("desbordes-movil");
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=430,900", "--remote-debugging-port=0", `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] });
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

/* Cajas de texto (una por línea) de cada nodo con texto propio bajo `raiz`. */
const MEDIR = `(raiz) => {
  const out = [];
  for (const e of [raiz, ...raiz.querySelectorAll("*")]) {
    const cs = getComputedStyle(e);
    if (cs.display === "none" || cs.visibility === "hidden") continue;
    const nodos = [...e.childNodes].filter((c) => c.nodeType === 3 && c.textContent.trim());
    for (const t of nodos) {
      const r = document.createRange(); r.selectNodeContents(t);
      const cajas = [...r.getClientRects()].filter((x) => x.width > 0 && x.height > 0)
        .map((x) => ({ l: x.left, r: x.right, t: x.top, b: x.bottom }));
      if (cajas.length) out.push({ texto: t.textContent.trim(), clase: typeof e.className === "string" ? e.className : "", cajas });
    }
  }
  return out;
}`;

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
  const esperar = async (expr, ms = 40000) => {
    const fin = Date.now() + ms;
    while (Date.now() < fin) { if (await evaluar(`!!(${expr})`)) return true; await dormir(80); }
    throw new Error(`no apareció: ${expr}`);
  };
  const ir = async (hash, listo) => {
    await cdp("Page.navigate", { url: "about:blank" });
    await dormir(100);
    await cdp("Page.navigate", { url: `${url}${hash}` });
    await esperar(listo);
    for (let i = 0; i < 40 && await evaluar(`!!document.querySelector("#precarga.on")`); i++) await dormir(100);
    await dormir(300);
  };
  const captura = async (nombre) => {
    if (!dirCapturas) return;
    const s = await cdp("Page.captureScreenshot", { format: "png" });
    writeFileSync(join(dirCapturas, `${nombre}.png`), Buffer.from(s.result.data, "base64"));
  };

  await cdp("Page.enable");
  await cdp("Runtime.enable");
  const salida = { anchos: {} };
  for (const w of ANCHOS) {
    await cdp("Emulation.setDeviceMetricsOverride", { width: w, height: 844, deviceScaleFactor: 2, mobile: true });
    const v = {};

    /* ── Resumen flotante del rubro ── */
    await ir(`#/categoria/${rubro}`, `document.querySelector('#vista .cg-rk-fila[data-marca="${marca}"]')`);
    await evaluar(`(() => { const f = document.querySelector('#vista .cg-rk-fila[data-marca="${marca}"]');
      f.scrollIntoView({ block: "center" }); f.click(); })()`);
    await esperar("document.querySelector('#vista .cg-flota.activa .cg-foco-puesto')");
    await dormir(500); /* la entrada del flotante dura 0,35 s */
    v.flota = await evaluar(`(() => {
      const medir = ${MEDIR};
      const f = document.querySelector("#vista .cg-flota.activa .cg-foco-resumen");
      const caja = (n) => { const r = n.getBoundingClientRect(); return { l: r.left, r: r.right, t: r.top, b: r.bottom }; };
      return {
        flota: caja(f),
        columnas: [...f.querySelectorAll(".cg-foco-puesto")].map((c) => ({ caja: caja(c), rotulo: caja(c.querySelector("dt")), textos: medir(c),
          puestoPx: [...c.querySelectorAll(".cg-foco-n")].map((x) => ({ texto: x.textContent, px: parseFloat(getComputedStyle(x).fontSize) })) })),
      };
    })()`);
    await captura(`flota-${w}`);

    /* ── Cabecera oscura de las tarjetas de la ficha ── */
    await ir(`#/marca/${marca}`, "document.querySelector('#vista .ficha .indice .card .cg-zona-cab')");
    v.ficha = await evaluar(`(() => {
      const medir = ${MEDIR};
      const caja = (n) => { const r = n.getBoundingClientRect(); return { l: r.left, r: r.right, t: r.top, b: r.bottom }; };
      return [...document.querySelectorAll("#vista .ficha .indice .card > .cg-zona-cab")]
        .filter((c) => /no tiene puesto/.test(c.textContent))
        .map((c) => {
          const h3 = c.querySelector("h3");
          const r = document.createRange(); r.selectNodeContents(h3);
          const lineas = new Set([...r.getClientRects()].filter((x) => x.width > 0).map((x) => Math.round(x.top))).size;
          return { caja: caja(c), titulo: h3.textContent, lineasDelTitulo: lineas, textos: medir(c) };
        });
    })()`);
    v.oficiales = await evaluar(`(() => {
      const o = document.querySelector("#vista .ficha .ofi");
      if (!o) return null;
      const r = o.getBoundingClientRect();
      const fuera = [...o.querySelectorAll("*")].filter((x) => x.getBoundingClientRect().width > 0)
        .filter((x) => x.getBoundingClientRect().right > r.right + 0.5)
        .map((x) => \`\${x.className || x.tagName} «\${x.textContent.trim().slice(0, 30)}»\`);
      return { marcas: o.querySelectorAll(".ofi-marca").length, fuera };
    })()`);
    v.anchoDeLaFicha = await evaluar("document.documentElement.scrollWidth");
    v.viewport = await evaluar("window.innerWidth");
    await evaluar(`(() => { const c = [...document.querySelectorAll("#vista .ficha .indice .card > .cg-zona-cab")]
      .find((x) => /no tiene puesto/.test(x.textContent)); if (c) { c.scrollIntoView({ block: "start" }); window.scrollBy(0, -140); } })()`);
    await dormir(400);
    await captura(`ficha-${w}`);
    salida.anchos[w] = v;
  }
  /* ── El medidor de una dimensión sin menciones (sola y comparando) ── */
  await cdp("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
  await ir(`#/categoria/${rubro}`, `document.querySelector('#vista .cg-rk-fila[data-marca="${marca}"]')`);
  const otraMarca = await evaluar(`[...document.querySelectorAll('#vista .cg-rk-fila[data-marca]')].map((f) => f.dataset.marca).find((m) => m !== ${JSON.stringify(marca)})`);
  const leerMedidor = () => evaluar(`(() => {
    const c = [...document.querySelectorAll("#vista .ficha .indice > .card")].find((x) => /Confiabilidad/.test((x.querySelector("h3") || {}).textContent || ""));
    const t = (sel) => [...c.querySelectorAll(sel)].map((x) => x.textContent.replace(/\\s+/g, " ").trim());
    const n = c.querySelector(".medidor .centro .n");
    return { centro: t(".medidor .centro").join(" "), texto: !!(n && n.classList.contains("n-texto")), frase: t(".frase"),
      unidad: !!c.querySelector(".medidor .centro .escala, .medidor .centro .n-fila .unidad"),
      letraCentro: n ? parseFloat(getComputedStyle(n).fontSize) : null,
      dif: t(".medidor .dif"), comparacion: t(".f-comp").join(" "),
      propias: [...c.querySelectorAll(".sups .f-sup")].filter((f) => f.querySelector(".nom") && f.querySelector(".nom").textContent)
        .map((f) => (f.querySelector(".v:not(.v-comparada)") || {}).textContent),
      comparadas: [...c.querySelectorAll(".sups .f-sup .v-comparada")].map((v) => v.textContent) };
  })()`);
  const fichaLista = "document.querySelector('#vista .ficha .indice .card .medidor')";
  await ir(`#/marca/${marca}`, fichaLista);
  salida.medidor = { sola: await leerMedidor() };
  await ir(`#/marca/${marca}?vs=${otraMarca}`, fichaLista);
  salida.medidor.propiaSin = await leerMedidor();
  await ir(`#/marca/${otraMarca}?vs=${marca}`, fichaLista);
  salida.medidor.comparadaSin = await leerMedidor();

  /* ── Pantalla baja (teléfono en horizontal): lo pegado sube con la página ── */
  const pegados = () => evaluar(`(() => {
    const vh = innerHeight, out = {};
    const ver = (k, sel) => { const n = document.querySelector(sel); if (!n) { out[k] = null; return; }
      const r = n.getBoundingClientRect(); out[k] = { pegado: r.bottom > 0 && r.top < vh, top: Math.round(r.top) }; };
    ver("cabecera", ".cabecera"); ver("volver", "#vista .cg-des-ancla"); ver("resumen", "#vista .cg-flota.activa");
    ver("barraFicha", "#vista .cg-volver-ficha");
    return out;
  })()`);
  salida.bajo = {};
  for (const [w, h] of [[750, 370], [844, 390], [1280, 480], [1280, 800], [390, 844]]) {
    await cdp("Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: 1, mobile: w < 1000 });
    const k = `${w}x${h}`;
    await ir(`#/categoria/${rubro}`, `document.querySelector('#vista .cg-rk-fila[data-marca="${marca}"]')`);
    /* Una marca elegida y la página bajada hasta la mitad de los rankings, lejos del final. */
    await evaluar(`(() => { const f = document.querySelector('#vista .cg-rk-fila[data-marca="${marca}"]'); f.click();
      const c = document.querySelector('#vista .cg-rk'); window.scrollTo(0, c.getBoundingClientRect().top + scrollY + 200); })()`);
    await dormir(600);
    const rubroVisto = await pegados();
    await ir(`#/marca/${marca}`, "document.querySelector('#vista .ficha .indice .card')");
    await evaluar("window.scrollTo(0, 1500)");
    await dormir(400);
    const fichaVista = await pegados();
    salida.bajo[k] = { cabecera: rubroVisto.cabecera, volver: rubroVisto.volver, resumen: rubroVisto.resumen,
      cabeceraFicha: fichaVista.cabecera, barraFicha: fichaVista.barraFicha };
  }

  salida.errores = errores;
  process.stdout.write(JSON.stringify(salida));
  ws.close();
}

main().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exitCode = 1; })
  .finally(() => { proc.kill(); });
