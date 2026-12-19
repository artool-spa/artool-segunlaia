/* Mira el color de la mención en «Las respuestas de la IA», en Chrome.
 *
 *   node resaltado_arnes_panel.mjs <url-panel> <chrome> <casos.json> [--capturas dir]
 *
 * `casos.json` es una lista de `{ nombre, marca, plataforma, pregunta, tema,
 * ancho, clase?, letra?, tarjeta?, abrir?, interaccion? }` (`clase`: mirar la
 * primera tarjeta con una mención de esa clase; `letra`: multiplicar la letra
 * de la leyenda; `tarjeta`: la respuesta i; `abrir`: abrir el globo de esa
 * etiqueta antes de la captura; `interaccion`: probar toque y teclado). Para cada caso abre la página en un documento limpio, con el tema
 * del sistema emulado (`claro` | `oscuro`) y el ancho pedido, y lee de la
 * PRIMERA tarjeta que nombra a la marca (o que tiene una mención de `clase`):
 *
 * - la leyenda de la página (si está, dónde va, si sus etiquetas caben en
 *   una fila y sus entradas);
 * - cada `<mark>`: clases, `title`, fondo, color del texto y su contraste
 *   (WCAG) contra el fondo efectivo;
 * - si la página desborda el ancho.
 *
 * Con `--capturas` guarda una captura de esa tarjeta por caso. Imprime JSON
 * por stdout; quien asevera es pytest. Chrome se cierra siempre (finally).
 */
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const [url, chrome, rutaCasos] = process.argv.slice(2, 5);
const iCap = process.argv.indexOf("--capturas");
const dirCapturas = iCap > 0 ? process.argv[iCap + 1] : null;
const casos = JSON.parse(readFileSync(rutaCasos, "utf8"));

const perfil = perfilTemporal("resaltado-panel");
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=1280,900", "--remote-debugging-port=0", `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
  "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] });

const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

/* Lo que se lee de la primera tarjeta con mención. El contraste se calcula
 * en la página: el fondo de `color-mix` solo existe ya resuelto ahí. */
const LECTURA = (clase) => `(() => {
  const CLASE = ${JSON.stringify(clase || null)};
  const rgb = (s) => {
    const c = document.createElement("canvas").getContext("2d");
    c.fillStyle = "#000"; c.fillStyle = s; c.fillRect(0, 0, 1, 1);
    const d = c.getImageData(0, 0, 1, 1).data;
    return [d[0], d[1], d[2], d[3] / 255];
  };
  const fondo = (n) => {
    for (let p = n; p; p = p.parentElement) {
      const c = rgb(getComputedStyle(p).backgroundColor);
      if (c[3] > 0.99) return c;
    }
    return [255, 255, 255, 1];
  };
  const lum = ([r, g, b]) => {
    const f = (v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
    return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
  };
  const contraste = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const hex = (c) => "#" + c.slice(0, 3).map((v) => v.toString(16).padStart(2, "0")).join("");
  const tarjetas = [...document.querySelectorAll(".rsp-tarjeta")];
  const sel = CLASE ? ".rsp-texto mark.mencion-" + CLASE : ".rsp-texto mark";
  const t = tarjetas.find((x) => x.querySelector(sel)) || tarjetas[0] || null;
  if (!t) return { hay: false, texto: (document.getElementById("vista") || {}).textContent };
  const ley = document.querySelector(".rsp .rsp-leyenda");
  const marks = [...t.querySelectorAll(".rsp-texto mark")].map((m) => {
    const bg = fondo(m), fg = rgb(getComputedStyle(m).color);
    return { texto: m.textContent, clases: [...m.classList], title: m.getAttribute("title"),
      fondo: hex(bg), tinta: hex(fg), contraste: Math.round(contraste(bg, fg) * 100) / 100,
      borde: getComputedStyle(m).boxShadow, contorno: getComputedStyle(m).outlineStyle };
  });
  return {
    hay: true,
    tema: document.documentElement.dataset.tema || null,
    leyenda: ley ? (() => {
      const zona = ley.closest(".rsp-zona");
      const sig = ley.nextElementSibling;
      const chips = [...ley.querySelectorAll(".rsp-ley-muestra")];
      const arriba = chips.map((m) => Math.round(m.getBoundingClientRect().top));
      const tit = ley.querySelector(".rsp-ley-tit");
      return {
        /* De la página, no de la tarjeta: primera cosa de la zona de
         * respuestas, antes de «Respuesta i de n» (o de la pista si no hay). */
        dentroDeTarjeta: !!ley.closest(".rsp-tarjeta"),
        primeraDeLaZona: !!zona && zona.firstElementChild === ley,
        antesDe: sig ? [...sig.classList].join(" ") : null,
        /* La pista desplaza por su cuenta: un desborde de la leyenda no se
         * ve en el ancho de la página, así que se mide en la leyenda misma. */
        desborda: [ley, ...ley.querySelectorAll(".rsp-ley-lista, .rsp-ley-item")]
          .some((n) => n.scrollWidth > n.clientWidth + 1 || n.getBoundingClientRect().right > zona.getBoundingClientRect().right + 1),
        unaFila: arriba.every((y) => Math.abs(y - arriba[0]) <= 1),
        filasBase: new Set(arriba.slice(0, 4)).size,
        letra: parseFloat(getComputedStyle(ley).fontSize),
        tituloEnLaFila: !!tit && chips.length > 0 && Math.abs(tit.getBoundingClientRect().top - chips[0].getBoundingClientRect().top) <= 4,
        texto: ley.textContent,
        fondo: hex(fondo(ley)),
        anchoEtiquetas: Math.round(ley.querySelector(".rsp-ley-lista").scrollWidth),
        anchoDisponible: Math.round(ley.clientWidth),
        titulo: tit ? tit.textContent : null,
        items: chips.map((m) => {
          const bg = fondo(m), fg = rgb(getComputedStyle(m).color);
          const ico = m.querySelector("svg.rsp-ley-i"), rb = m.getBoundingClientRect();
          const txt = m.querySelector("span");
          return { clases: [...m.classList], nombre: m.textContent, title: m.getAttribute("title"),
            etiqueta: m.tagName.toLowerCase(), tipo: m.getAttribute("type"),
            expandida: m.getAttribute("aria-expanded"), controla: m.getAttribute("aria-controls"),
            /* El ícono: dentro de la etiqueta, a la derecha del texto. */
            icono: ico ? { dentro: m.contains(ico), alaDerecha: !!txt && ico.getBoundingClientRect().left >= txt.getBoundingClientRect().right - 0.5,
              alBorde: rb.right - ico.getBoundingClientRect().right <= 8, ancho: Math.round(ico.getBoundingClientRect().width),
              /* Trazo y relleno con currentColor (o sin relleno): sigue el color de la etiqueta. */
              color: [...ico.querySelectorAll("*")].every((n) => ["stroke", "fill"].every((a) => {
                const v = n.getAttribute(a); return v === null || v === "none" || v === "currentColor"; })) } : null,
            fondo: hex(bg), contraste: Math.round(contraste(bg, fg) * 100) / 100 };
        }),
      };
    })() : null,
    fondoTarjeta: hex(fondo(t)),
    leyendasEnLaPagina: document.querySelectorAll(".rsp-leyenda").length,
    marks,
    ancho: { pagina: document.documentElement.scrollWidth, ventana: window.innerWidth },
  };
})()`;

let cerrarWs = () => {};

async function main() {
  const p = await esperarPuerto(perfil, proc);
  const info = await (await fetch(`http://127.0.0.1:${p}/json/list`)).json();
  const ws = new WebSocket(info.find((t) => t.type === "page").webSocketDebuggerUrl);
  cerrarWs = () => ws.close();
  await new Promise((ok, mal) => { ws.onopen = ok; ws.onerror = mal; });
  let n = 0;
  const pend = new Map();
  const errores = [];
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pend.has(msg.id)) { pend.get(msg.id)(msg); pend.delete(msg.id); return; }
    if (msg.method === "Runtime.exceptionThrown") errores.push(msg.params.exceptionDetails.exception?.description || msg.params.exceptionDetails.text);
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
  const esperar = async (expr, tope = 600) => {
    for (let i = 0; i < tope; i++) {
      if (await evaluar(expr).catch(() => false)) return true;
      await dormir(100);
    }
    return false;
  };
  await cdp("Page.enable");
  await cdp("Runtime.enable");

  /* El estado de los globos de la leyenda, de una mirada. */
  const GLOBOS = `(() => {
    const tips = [...document.querySelectorAll(".rsp-leyenda [role=tooltip]")];
    const vis = tips.filter((t) => !t.hidden && t.getClientRects().length > 0);
    const bs = [...document.querySelectorAll(".rsp-ley-muestra")];
    const t = vis[0];
    const r = t ? t.getBoundingClientRect() : null;
    return {
      visibles: vis.length,
      texto: t ? t.textContent : null,
      expandidas: bs.map((b) => b.getAttribute("aria-expanded")),
      describe: bs.map((b) => b.getAttribute("aria-describedby")),
      idGlobo: t ? t.id : null,
      controlan: bs.map((b) => b.getAttribute("aria-controls")),
      foco: bs.indexOf(document.activeElement),
      dentroDeLaVentana: r ? (r.left >= 0 && r.right <= innerWidth && r.top >= 0) : null,
      bordes: r ? [Math.round(r.left), Math.round(r.right), innerWidth] : null,
      ancho: r ? Math.round(r.width) : null,
    };
  })()`;
  const centro = async (sel) => evaluar(`(() => { const n = document.querySelector(${JSON.stringify(sel)}); n.scrollIntoView({ block: "center" }); const r = n.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()`);
  const tocar = async (sel) => {
    const p = await centro(sel);
    await dormir(80);
    await cdp("Input.dispatchTouchEvent", { type: "touchStart", touchPoints: [{ x: p.x, y: p.y }] });
    await cdp("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
    await dormir(250);
  };
  const tecla = async (key, code, vk) => {
    await cdp("Input.dispatchKeyEvent", { type: "keyDown", key, code, windowsVirtualKeyCode: vk, ...(key === "Enter" ? { text: "\r" } : {}) });
    await cdp("Input.dispatchKeyEvent", { type: "keyUp", key, code, windowsVirtualKeyCode: vk });
    await dormir(150);
  };
  /* Toque, otro toque, toque fuera, teclado y Escape, y la etiqueta del
   * extremo derecho. Con el toque emulado: el que no sirve con `title`. */
  const interactuar = async () => {
    const r = {};
    await cdp("Emulation.setTouchEmulationEnabled", { enabled: true, maxTouchPoints: 5 });
    try {
      r.inicio = await evaluar(GLOBOS);
      await tocar(".rsp-ley-muestra.mencion-positiva");
      r.toque = await evaluar(GLOBOS);
      await tocar(".rsp-ley-muestra.mencion-negativa");
      r.otroToque = await evaluar(GLOBOS);
      await tocar(".rsp-cab h2");
      r.toqueFuera = await evaluar(GLOBOS);
      const ultima = await evaluar(`(() => { const bs = [...document.querySelectorAll(".rsp-ley-muestra")]; return "." + [...bs[bs.length - 1].classList].join("."); })()`);
      await tocar(ultima);
      r.extremoDerecho = await evaluar(GLOBOS);
      await tocar(ultima);
      r.segundoToqueCierra = await evaluar(GLOBOS);
    } finally {
      await cdp("Emulation.setTouchEmulationEnabled", { enabled: false });
    }
    await evaluar(`document.querySelector(".rsp-ley-muestra.mencion-mixta").focus()`);
    await tecla("Enter", "Enter", 13);
    r.teclado = await evaluar(GLOBOS);
    /* Con teclado no hay toque fuera que cierre: abrir otra con Enter
     * tiene que cerrar la anterior. */
    await evaluar(`document.querySelector(".rsp-ley-muestra.mencion-neutra").focus()`);
    await tecla("Enter", "Enter", 13);
    r.otraConTeclado = await evaluar(GLOBOS);
    await evaluar(`document.querySelector(".rsp-ley-muestra.mencion-mixta").focus()`);
    await tecla("Enter", "Enter", 13);
    await tecla("Escape", "Escape", 27);
    r.escape = await evaluar(GLOBOS);
    return r;
  };

  const salida = { errores, casos: {} };
  for (const c of casos) {
    const ancho = c.ancho || 1280;
    await cdp("Emulation.setDeviceMetricsOverride", { width: ancho, height: 1800, deviceScaleFactor: ancho < 600 ? 2 : 1, mobile: ancho < 600 });
    await cdp("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: c.tema === "oscuro" ? "dark" : "light" }] });
    await cdp("Page.navigate", { url: "about:blank" });
    await dormir(80);
    await cdp("Page.navigate", { url: `${url}#/marca/${c.marca}/respuestas?plataforma=${c.plataforma}&pregunta=${c.pregunta}` });
    await esperar(`(() => { const v = document.getElementById("vista"); return !!v && !v.querySelector(".rsp-cargando") && !!v.querySelector(".rsp-tarjeta, .rsp-vacio, .rsp-error"); })()`);
    await dormir(300);
    /* `letra`: la letra de la leyenda multiplicada (la de un sistema con
     * texto grande), sobre lo que la página pintó. */
    if (c.letra) {
      await evaluar(`(() => { const l = document.querySelector(".rsp .rsp-leyenda"); if (!l) return;
        const px = parseFloat(getComputedStyle(l).fontSize) * ${Number(c.letra)};
        const st = document.createElement("style");
        st.textContent = ".rsp .rsp-leyenda { font-size: " + px + "px !important; }";
        document.head.append(st); })()`);
      await dormir(200);
    }
    const leido = await evaluar(LECTURA(c.clase));
    if (c.interaccion && leido.leyenda) leido.interaccion = await interactuar();
    /* `tarjeta`: lo que muestra la respuesta i (sus resaltados y su texto). */
    if (c.tarjeta) {
      leido.tarjeta = await evaluar(`(() => { const t = document.querySelectorAll(".rsp-tarjeta")[${c.tarjeta - 1}];
        return t ? { marks: t.querySelectorAll(".rsp-texto mark").length, texto: t.querySelector(".rsp-texto").textContent } : null; })()`);
    }
    if (c.abrir && leido.leyenda) {
      await evaluar(`(() => { const b = document.querySelector(".rsp-ley-muestra.mencion-${c.abrir}"); if (b) b.click(); })()`);
      await dormir(150);
    }
    if (dirCapturas && leido.hay) {
      await evaluar(`(() => { const b = [...document.querySelectorAll('[role="dialog"].ck button')].find((x) => /Rechazar/.test(x.textContent)); if (b) b.click(); })()`);
      await esperar(`!(window.precarga && window.precarga.visible())`, 100);
      /* La tarjeta con mención, a la vista; la captura va de la pregunta
       * hasta un poco más abajo de la primera mención. */
      /* Primero se lleva la tarjeta a la vista con la flecha «siguiente»
       * de la propia página (la pista se reacomoda sola si se la desplaza
       * por fuera) y, ya quieta, se mide. */
      const indice = c.tarjeta ? c.tarjeta - 1
        : await evaluar(`[...document.querySelectorAll(".rsp-tarjeta")].findIndex((x) => x.querySelector(${JSON.stringify(c.clase ? ".rsp-texto mark.mencion-" + c.clase : ".rsp-texto mark")}))`);
      for (let k = 0; k < indice; k++) {
        await evaluar(`(() => { const b = document.querySelector(".rsp-sig"); if (b) b.click(); })()`);
        await dormir(700);
      }
      await dormir(600);
      const caja = await evaluar(`(() => {
        const ts = [...document.querySelectorAll(".rsp-tarjeta")];
        const t = ${c.tarjeta ? `ts[${c.tarjeta - 1}]` : `ts.find((x) => x.querySelector(${JSON.stringify(c.clase ? ".rsp-texto mark.mencion-" + c.clase : ".rsp-texto mark")})) || ts[0]`};
        const r = t.getBoundingClientRect();
        const m = t.querySelector(${JSON.stringify(c.clase ? ".rsp-texto mark.mencion-" + c.clase : ".rsp-texto mark")});
        const fin = m ? Math.min(r.bottom, m.getBoundingClientRect().bottom + 260) : r.bottom;
        /* Desde el selector «Pregunta»: la leyenda va entre él y la tarjeta. */
        const arriba = (document.querySelector(".rsp-campo") || t).getBoundingClientRect().top;
        return { x: Math.max(0, r.left + scrollX - 8), y: Math.max(0, arriba + scrollY - 8),
                 w: Math.min(r.width + 16, innerWidth), h: fin - arriba + 16 };
      })()`);
      await dormir(500);
      mkdirSync(dirCapturas, { recursive: true });
      const shot = await cdp("Page.captureScreenshot", { format: "png", captureBeyondViewport: false,
        clip: { x: caja.x, y: caja.y, width: caja.w, height: caja.h, scale: 1 } });
      const ruta = join(dirCapturas, `${c.nombre}.png`);
      writeFileSync(ruta, Buffer.from(shot.result.data, "base64"));
      leido.captura = ruta;
    }
    salida.casos[c.nombre] = leido;
  }
  process.stdout.write(JSON.stringify(salida, null, 1));
}

async function limpiar() {
  try { cerrarWs(); } catch { /* ya cerrado */ }
  proc.kill("SIGKILL");
  await new Promise((ok) => (proc.exitCode === null ? proc.once("exit", ok) : ok()));
}

let falla = null;
try { await main(); } catch (e) { falla = e; } finally { await limpiar(); }
if (falla) {
  console.error(falla?.stack || String(falla));
  process.exit(1);
}
