/* El botón de opinar, USADO: se selecciona texto, se abre, se captura, se
 * descarta y se envía — en un Chrome de verdad, contra el panel de verdad.
 *
 * Lo que no se puede mirar de otra forma:
 *
 * 1. **La cita.** `getSelection()` no existe fuera de un navegador, y el
 *    momento en que se captura —`pointerdown`, antes de que el click se
 *    lleve la selección— es justamente lo que un DOM de juguete no tiene.
 * 2. **Qué manda el navegador.** El servidor ya está probado contra un POST
 *    adversario; lo que falta es la otra mitad: que el formulario no mande
 *    de más. Eso se lee del cuerpo REAL que sale por `fetch`.
 * 3. **La captura.** `getDisplayMedia` se reemplaza por un flujo de un
 *    `<canvas>` —un `MediaStream` de verdad, no un objeto inventado— así
 *    que el camino que corre es el mismo: un cuadro, el lienzo, el PNG. Y
 *    con una pista de verdad se puede preguntar si quedó `ended`, que es
 *    la única forma de comprobar el `stop()`.
 *
 * Imprime JSON por stdout; quien asevera es pytest.
 */
import { mkdtempSync, readFileSync, rmSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const url = process.argv[2];
const chrome = process.argv[3];

const perfil = perfilTemporal("opinar-panel");
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=1280,900", "--remote-debugging-port=0",
  `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
  "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] }); // stderr: lo lee esperarPuerto

const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

const puerto = () => esperarPuerto(perfil, proc);

/* Anota el cuerpo de cada POST a /api/feedback y lo deja seguir. Es la
 * única forma de ver lo que el formulario manda DE VERDAD: el servidor
 * guarda la fila ya derivada, así que desde allá no se distingue «el
 * navegador no lo mandó» de «el servidor lo ignoró». */
const ESPIA = `(() => {
  window.__enviados = [];
  const original = window.fetch;
  window.fetch = async (u, opciones, ...resto) => {
    if (String(u).includes("/api/feedback") && opciones && opciones.body) {
      try { window.__enviados.push(JSON.parse(opciones.body)); }
      catch { window.__enviados.push({ __ilegible: true }); }
    }
    return original(u, opciones, ...resto);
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
  const ev = async (expr) => {
    const r = await cdp("Runtime.evaluate", {
      expression: expr, returnByValue: true, awaitPromise: true,
    });
    const d = r.result?.exceptionDetails;
    if (d) throw new Error(JSON.stringify(d).slice(0, 1500));
    return r.result.result.value;
  };
  /* Espera a que una expresión dé verdadero. Un `sleep` fijo esconde una
   * carrera: pasa en esta máquina y falla en la de al lado. */
  const hasta = async (expr, cuantos = 120) => {
    for (let i = 0; i < cuantos; i++) {
      if (await ev(expr)) return true;
      await dormir(50);
    }
    return false;
  };

  await cdp("Page.enable");
  await cdp("Runtime.enable");
  await cdp("Page.addScriptToEvaluateOnNewDocument", { source: ESPIA });
  await cdp("Page.navigate", { url });
  for (let i = 0; i < 200 && !eventos.includes("Page.loadEventFired"); i++) {
    await dormir(50);
  }
  if (!await hasta(`!!document.getElementById("opinar-btn")`)) {
    throw new Error("el botón de opinar no se montó nunca");
  }

  const salida = { vistas: {}, pasos: {} };

  // ── 1 · El botón, en las cuatro vistas ─────────────────────────────────
  for (const [nombre, hash] of [
    ["grilla", "#/categorias"],
    ["categoria", "#/categoria/mutuales-seguridad"],
    ["marca", "#/marca/mutual"],
    ["celda", "#/marca/mutual/superficie/gemini"],
  ]) {
    await ev(`location.hash = ${JSON.stringify(hash)}`);
    await hasta(`location.hash === ${JSON.stringify(hash)} &&
      !document.querySelector("#vista .cargando")`);
    await dormir(150);
    salida.vistas[nombre] = await ev(`(() => {
      const b = document.getElementById("opinar-btn");
      if (!b) return { hay: false };
      const cs = getComputedStyle(b);
      const r = b.getBoundingClientRect();
      // Lo que importa no es que esté en el DOM: es que se pueda apretar.
      // \`elementFromPoint\` en su centro contesta esa pregunta y es inmune
      // a cómo esté tapado.
      const centro = document.elementFromPoint(
        r.left + r.width / 2, r.top + r.height / 2);
      return {
        hay: true,
        seVe: cs.display !== "none" && cs.visibility !== "hidden" &&
              r.width > 0 && r.height > 0,
        posicion: cs.position,
        alcanzable: !!centro && (centro === b || b.contains(centro)),
        dentroDelViewport: r.right <= innerWidth + 1 && r.bottom <= innerHeight + 1,
        hash: location.hash,
      };
    })()`);
  }

  // Las utilidades que usan los pasos de abajo. Se definen UNA vez.
  await ev(`(() => {
    /* Deja la selección puesta y devuelve lo seleccionado. Separado del
     * click a propósito: el paso que prueba la cita aprieta el botón con
     * un evento de ratón DE VERDAD, por CDP, que es lo único que limpia la
     * selección como la limpia una persona. Con un \`click()\` sintético la
     * selección sobrevive, y entonces leerla en \`pointerdown\` o leerla en
     * \`click\` da lo mismo: el test no probaría nada. Lo descubrió una
     * mutación — mover la lectura al click sobrevivía. */
    window.__seleccionar = (textoASeleccionar) => {
      const sel = getSelection();
      sel.removeAllRanges();
      if (textoASeleccionar) {
        const paseo = document.createTreeWalker(
          document.getElementById("vista"), NodeFilter.SHOW_TEXT);
        let nodo;
        while ((nodo = paseo.nextNode())) {
          if (nodo.textContent.trim().length > 3) break;
        }
        if (!nodo) return null;
        const r = document.createRange();
        r.selectNodeContents(nodo);
        sel.addRange(r);
      }
      return String(getSelection() || "");
    };
    window.__abrir = (textoASeleccionar) => {
      const sel = getSelection();
      sel.removeAllRanges();
      if (textoASeleccionar) {
        // Se selecciona un nodo de texto REAL de la pantalla, que es lo que
        // hace una persona; no se escribe la cita a mano en ninguna parte.
        const paseo = document.createTreeWalker(
          document.getElementById("vista"), NodeFilter.SHOW_TEXT);
        let nodo;
        while ((nodo = paseo.nextNode())) {
          if (nodo.textContent.trim().length > 3) break;
        }
        if (!nodo) return null;
        const r = document.createRange();
        r.selectNodeContents(nodo);
        sel.addRange(r);
      }
      const b = document.getElementById("opinar-btn");
      /* Lo seleccionado se lee ACÁ, antes del click: el click se lo lleva.
       * Leerlo después devolvía la cadena vacía y el test comparaba la
       * cita contra nada. */
      const antes = String(getSelection() || "");
      b.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
      b.click();
      return antes;
    };
    window.__estadoDelFormulario = () => ({
      abierto: !document.getElementById("opinar").hidden,
      citaVisible: !document.getElementById("opinar-cita").hidden,
      cita: document.getElementById("opinar-cita-texto").textContent,
      aviso: document.getElementById("opinar-aviso").textContent,
      avisoEsError: document.getElementById("opinar-aviso").classList.contains("malo"),
      previaVisible: !document.getElementById("opinar-previa").hidden,
      previaConImagen: !!document.querySelector("#opinar-previa img[src]"),
      cuenta: document.getElementById("opinar-cuenta").textContent,
      textoDelBotonDeFoto: document.getElementById("opinar-tomar").textContent,
    });
    window.__escribir = (t, tipo) => {
      const ta = document.getElementById("opinar-texto");
      ta.value = t;
      ta.dispatchEvent(new Event("input", { bubbles: true }));
      if (tipo) {
        const r = document.querySelector(
          "input[name='opinar-tipo'][value='" + tipo + "']");
        /* Sin la opción no se elige nada, y el test del tipo enviado lo
         * dice; reventar acá tumbaría todos los tests por el setup. */
        if (r) r.checked = true;
      }
    };
    window.__enviar = () => document.getElementById("opinar-enviar").click();
    /* Si el aviso se ve DE VERDAD: dentro de la ventana y siendo lo que hay
     * en el píxel de su centro. Un aviso bajo el pliegue de la caja está en
     * el DOM con su texto y nadie lo lee. */
    window.__avisoALaVista = () => {
      const a = document.getElementById("opinar-aviso");
      const r = a.getBoundingClientRect();
      if (!r.width || !r.height) return { seVe: false, motivo: "sin tamaño" };
      const x = r.left + Math.min(r.width / 2, 20), y = r.top + r.height / 2;
      const en = document.elementFromPoint(x, y);
      return { seVe: r.top >= 0 && r.bottom <= innerHeight && !!en && (en === a || a.contains(en)),
               rect: [r.left, r.top, r.right, r.bottom], alto: innerHeight,
               loQueHay: en ? (en.id || en.className) : null };
    };
    window.__capturar = () => document.getElementById("opinar-tomar").click();
    window.__descartar = () => {
      const b = [...document.querySelectorAll("#opinar-previa button")]
        .find((x) => x.textContent.includes("Descartar"));
      b.click();
    };
    /* Reemplaza \`navigator.mediaDevices\`. Lo que devuelve el modo
     * \`sirve\` es un MediaStream REAL —el de un canvas— así que el camino
     * que corre es el mismo que en una captura de verdad, y la pista se
     * puede interrogar después. */
    window.__ponerCaptura = (modo) => {
      window.__pistas = [];
      let valor;
      if (modo === "ninguno") valor = {};
      else if (modo === "enorme") {
        /* Ruido puro, alto y angosto: ni reescalado al ancho más chico el
         * PNG entra en el tope, porque el ruido no se comprime. */
        valor = {
          getDisplayMedia: async () => {
            const c = document.createElement("canvas");
            c.width = 1000; c.height = 4000;
            const ctx = c.getContext("2d");
            const img = ctx.createImageData(c.width, c.height);
            for (let i = 0; i < img.data.length; i += 4) {
              img.data[i] = Math.random() * 256;
              img.data[i + 1] = Math.random() * 256;
              img.data[i + 2] = Math.random() * 256;
              img.data[i + 3] = 255;
            }
            ctx.putImageData(img, 0, 0);
            const flujo = c.captureStream(30);
            window.__pistas.push(...flujo.getTracks());
            return flujo;
          },
        };
      }
      else if (modo === "cancela") {
        valor = { getDisplayMedia: () => Promise.reject(new DOMException("NotAllowedError")) };
      } else {
        valor = {
          getDisplayMedia: async () => {
            const c = document.createElement("canvas");
            c.width = 800; c.height = 600;
            const ctx = c.getContext("2d");
            ctx.fillStyle = "#1f4e79";
            ctx.fillRect(0, 0, c.width, c.height);
            ctx.fillStyle = "#fff";
            ctx.fillRect(40, 40, 300, 120);
            const flujo = c.captureStream(30);
            window.__pistas.push(...flujo.getTracks());
            return flujo;
          },
        };
      }
      Object.defineProperty(navigator, "mediaDevices",
        { value: valor, configurable: true });
    };
    window.__pistasVivas = () =>
      (window.__pistas || []).map((p) => p.readyState);
  })()`);

  /* Un click de VERDAD, por el canal de entrada del navegador. Es lo único
   * que reproduce el efecto que importa acá: apretar un botón colapsa la
   * selección que había en la página. */
  const clicDeVerdad = async (selector) => {
    const c = await ev(`(() => {
      const r = document.querySelector(${JSON.stringify(selector)})
        .getBoundingClientRect();
      return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
    })()`);
    for (const type of ["mousePressed", "mouseReleased"]) {
      await cdp("Input.dispatchMouseEvent", {
        type, x: c.x, y: c.y, button: "left", buttons: 1, clickCount: 1,
      });
    }
  };

  const paso = async (clave, cuerpo) => { salida.pasos[clave] = await cuerpo(); };

  /* Una tecla de VERDAD, por el canal de entrada: es lo que dispara el
   * `keydown` del documento igual que una persona. */
  const tecla = async (key, { shift = false } = {}) => {
    const codigos = { Escape: 27, Tab: 9 };
    const base = { key, code: key, windowsVirtualKeyCode: codigos[key],
                   nativeVirtualKeyCode: codigos[key], modifiers: shift ? 8 : 0 };
    await cdp("Input.dispatchKeyEvent", { type: "rawKeyDown", ...base });
    await cdp("Input.dispatchKeyEvent", { type: "keyUp", ...base });
  };

  /* Esperar a que el POST salga NO es esperar a que termine: el espía anota
   * en `fetch`, y `cerrarOpinar` corre recién con la respuesta. Sin esperar
   * las dos cosas, el paso siguiente abría el formulario y el envío
   * anterior se lo cerraba por detrás — una carrera que daba un fallo que
   * no era del panel. */
  const enviarYEsperar = async (cuantos) => {
    await ev(`window.__enviar()`);
    return await hasta(
      `window.__enviados.length === ${cuantos} &&
       document.getElementById("opinar").hidden`, 200);
  };

  // ── 2 · Abrir con texto seleccionado: la cita ──────────────────────────
  await ev(`location.hash = "#/marca/mutual"`);
  await hasta(`location.hash === "#/marca/mutual" && !document.querySelector("#vista .cargando")`);
  await dormir(150);
  await paso("conSeleccion", async () => {
    const seleccionado = await ev(`window.__seleccionar(true)`);
    await clicDeVerdad("#opinar-btn");
    await hasta(`!document.getElementById("opinar").hidden`);
    return {
      seleccionado,
      // Lo que quedó seleccionado DESPUÉS del click. Es la prueba de que el
      // click se la lleva, y por lo tanto de que leerla en `click` habría
      // dado vacío.
      seleccionadoDespues: await ev(`String(getSelection() || "")`),
      ...(await ev(`window.__estadoDelFormulario()`)),
      // La selección de la página se pierde DESPUÉS de abrir (la persona
      // hace clic en otro lado): la cita tiene que seguir siendo la misma.
      // «selectionchange» llega en una tarea aparte: se espera un rato
      // antes de leer, o un formulario que reaccionara a él no se vería.
      citaTrasPerderLaSeleccion: await ev(`(async () => {
        getSelection().removeAllRanges();
        await new Promise((r) => setTimeout(r, 150));
        return document.getElementById("opinar-cita-texto").textContent;
      })()`),
    };
  });

  // ── 3 · Enviar sin foto, y mirar lo que salió por el cable ─────────────
  await ev(`window.__escribir("la cifra de la ficha no cuadra", "dato")`);
  await enviarYEsperar(1);
  await paso("envioSimple", async () => ({
    cuerpo: await ev(`window.__enviados[0]`),
    cerro: await ev(`document.getElementById("opinar").hidden`),
    gracias: await ev(
      `(document.querySelector(".opinar-gracias") || {}).textContent || ""`),
  }));

  // ── 4 · Abrir SIN selección: no hay cita ───────────────────────────────
  await ev(`window.__abrir(false)`);
  await paso("sinSeleccion", async () => ev(`window.__estadoDelFormulario()`));
  await ev(`document.getElementById("opinar-cancelar").click()`);

  // ── 5 · Captura que funciona ───────────────────────────────────────────
  await ev(`window.__ponerCaptura("sirve")`);
  await ev(`window.__abrir(false)`);
  await ev(`window.__capturar()`);
  await hasta(`!document.getElementById("opinar-previa").hidden`, 200);
  await paso("conCaptura", async () => ({
    ...(await ev(`window.__estadoDelFormulario()`)),
    pistas: await ev(`window.__pistasVivas()`),
    anchoDeLaPrevia: await ev(
      `(document.querySelector("#opinar-previa img") || {}).naturalWidth || 0`),
  }));

  await ev(`window.__escribir("este gráfico sale raro", "otro")`);
  await enviarYEsperar(2);
  await paso("envioConFoto", async () => {
    const c = await ev(`(() => {
      const e = window.__enviados[1];
      return { ...e, imagen_png: undefined,
               tieneImagen: typeof e.imagen_png === "string",
               bytesDeLaImagen: e.imagen_png ? e.imagen_png.length : 0 };
    })()`);
    return c;
  });

  // ── 6 · Capturar y DESCARTAR ───────────────────────────────────────────
  await ev(`window.__abrir(false)`);
  await ev(`window.__capturar()`);
  await hasta(`!document.getElementById("opinar-previa").hidden`, 200);
  await ev(`window.__descartar()`);
  await ev(`window.__escribir("sin foto, gracias", "texto")`);
  await enviarYEsperar(3);
  await paso("trasDescartar", async () => ({
    cuerpo: await ev(`(() => {
      const e = window.__enviados[2];
      return { ...e, imagen_png: undefined,
               tieneImagen: typeof e.imagen_png === "string" };
    })()`),
  }));

  // ── 7 · Un navegador que no sabe capturar ──────────────────────────────
  await ev(`window.__ponerCaptura("ninguno")`);
  await ev(`window.__abrir(false)`);
  await ev(`window.__capturar()`);
  await hasta(`document.getElementById("opinar-aviso").textContent.length > 0`, 100);
  const sinSoporte = await ev(`window.__estadoDelFormulario()`);
  await ev(`window.__escribir("sin soporte de captura", "clasificacion")`);
  const mandoSinSoporte = await enviarYEsperar(4);
  await paso("sinSoporte", async () => ({
    ...sinSoporte,
    mando: mandoSinSoporte,
    cuerpo: await ev(`(() => {
      const e = window.__enviados[3] || {};
      return { ...e, imagen_png: undefined,
               tieneImagen: typeof e.imagen_png === "string" };
    })()`),
    cerro: await ev(`document.getElementById("opinar").hidden`),
  }));

  // ── 8 · La persona cancela el diálogo del navegador ────────────────────
  await ev(`window.__ponerCaptura("cancela")`);
  await ev(`window.__abrir(false)`);
  await ev(`window.__capturar()`);
  await dormir(300);
  const cancelado = await ev(`window.__estadoDelFormulario()`);
  await ev(`window.__escribir("cancelé el diálogo a propósito", "otro")`);
  const mandoCancelado = await enviarYEsperar(5);
  await paso("cancelada", async () => ({
    ...cancelado,
    mando: mandoCancelado,
    cerro: await ev(`document.getElementById("opinar").hidden`),
  }));

  // ── 9 · El comentario vacío no sale ────────────────────────────────────
  await ev(`window.__ponerCaptura("sirve")`);
  await ev(`window.__abrir(false)`);
  await ev(`window.__escribir("   ", null)`);
  await ev(`window.__enviar()`);
  await dormir(300);
  await paso("vacio", async () => ({
    ...(await ev(`window.__estadoDelFormulario()`)),
    enviados: await ev(`window.__enviados.length`),
    avisoALaVista: await ev(`window.__avisoALaVista()`),
  }));

  // ── 10 · Una cita más larga que el tope: se avisa, no se recorta ───────
  await ev(`(() => {
    document.getElementById("opinar-cita-texto").textContent = "c".repeat(3000);
    document.getElementById("opinar-cita").hidden = false;
  })()`);
  await ev(`window.__escribir("la cita es larguísima", "texto")`);
  await ev(`window.__enviar()`);
  await dormir(300);
  await paso("citaLarga", async () => ({
    ...(await ev(`window.__estadoDelFormulario()`)),
    enviados: await ev(`window.__enviados.length`),
  }));

  // ── 11 · Un comentario más largo que el tope: se avisa, no se recorta ──
  // Sin la cita larga del paso anterior: si no, el aviso sería el de la cita.
  await ev(`[...document.querySelectorAll("#opinar-cita button")]
    .find((b) => b.textContent.includes("Quitar")).click()`);
  await ev(`window.__escribir("x".repeat(${4001}), "texto")`);
  await ev(`window.__enviar()`);
  await dormir(300);
  await paso("comentarioLargo", async () => ({
    ...(await ev(`window.__estadoDelFormulario()`)),
    enviados: await ev(`window.__enviados.length`),
    largoEnElCuadro: await ev(`document.getElementById("opinar-texto").value.length`),
    cuentaPasada: await ev(`document.getElementById("opinar-cuenta").classList.contains("pasado")`),
  }));
  await ev(`window.__escribir("", null)`);
  await ev(`document.getElementById("opinar-cancelar").click()`);
  await hasta(`document.getElementById("opinar").hidden`, 200);

  /* Las utilidades del movimiento. `__cuadro(fase)` congela la animación de
   * la caja en esa fase (0 = principio, 1 = final) y devuelve QUÉ parte de
   * la caja se ve —su rectángulo menos el recorte— junto al del botón. Es
   * la única forma de mirar «nace del botón» sin depender de la hora. */
  await ev(`(() => {
    const rect = (n) => { const r = n.getBoundingClientRect();
      return { x: r.left, y: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height }; };
    window.__rect = rect;
    window.__cuadro = (fase) => {
      const caja = document.getElementById("opinar-caja");
      const anims = caja.getAnimations();
      if (!anims.length) return { sinAnimacion: true };
      const a = anims[0];
      const dur = a.effect.getTiming().duration;
      a.pause();
      a.currentTime = fase >= 1 ? dur - 1 : fase * dur;
      const cs = getComputedStyle(caja);
      const c = rect(caja);
      const m = /inset\\(([-\\d.]+)px ([-\\d.]+)px ([-\\d.]+)px ([-\\d.]+)px/.exec(cs.clipPath);
      const visible = m
        ? { x: c.x + +m[4], y: c.y + +m[1], r: c.r - +m[2], b: c.b - +m[3] }
        : { x: c.x, y: c.y, r: c.r, b: c.b };
      const props = a.effect.getKeyframes().flatMap((k) => Object.keys(k))
        .filter((k) => !["offset", "easing", "composite", "computedOffset"].includes(k));
      const out = {
        clip: cs.clipPath, visible, caja: c, opacidad: +cs.opacity,
        boton: rect(document.getElementById("opinar-btn")),
        propiedades: [...new Set(props)],
        movimiento: document.getElementById("opinar").dataset.movimiento,
        duracion: dur,
      };
      a.play();
      return out;
    };
    window.__foco = () => {
      const ae = document.activeElement;
      return { id: ae && ae.id, nombre: ae && ae.name, valor: ae && ae.value,
               enLaCaja: document.getElementById("opinar-caja").contains(ae) };
    };
  })()`);

  const abierto = `document.getElementById("opinar").dataset.estado === "abierto"`;
  const cerrado = `document.getElementById("opinar").hidden`;

  // ── 12 · Los textos, tal como se ven ───────────────────────────────────
  await clicDeVerdad("#opinar-btn");
  await hasta(abierto, 200);
  await paso("textos", async () => ev(`(() => {
    const t = (s) => [...document.querySelectorAll(s)].map((n) => n.textContent.trim());
    return {
      antetitulo: t(".opinar-antetitulo")[0] ?? null,
      encabezados: [...document.querySelectorAll("#opinar-caja h1, #opinar-caja h2, #opinar-caja h3")].map((h) => h.tagName + ":" + h.textContent.trim()),
      titulo: t("#opinar-titulo")[0],
      bajada: t("#opinar-bajada")[0],
      rotulos: t(".opinar-rotulo"),
      ayudas: t(".opinar-ayuda"),
      tipos: t(".opinar-tipo-nombre"),
      detalles: t(".opinar-tipo-detalle"),
      botones: t(".opinar-pie button"),
      pantallazo: t("#opinar-tomar")[0],
      etiquetaDelDialogo: (document.getElementById(
        document.getElementById("opinar-caja").getAttribute("aria-labelledby") || "") || {}).textContent || null,
      todo: document.getElementById("opinar-caja").textContent,
      // Las opciones son radios de verdad, ocultos a la vista y no al teclado.
      radios: [...document.querySelectorAll("input[name='opinar-tipo']")].map((r) => r.value),
    };
  })()`));

  // ── 13 · Elegir una tarjeta con el ratón elige su radio ────────────────
  await clicDeVerdad(".opinar-tipo:nth-child(3)");
  await paso("tarjeta", async () => ({
    elegido: await ev(`document.querySelector("input[name='opinar-tipo']:checked").value`),
  }));

  // ── 14 · Foco: entra al abrir, Tab no se escapa, vuelve al cerrar ──────
  await ev(`document.getElementById("opinar-cancelar").click()`);
  await hasta(cerrado, 200);
  await clicDeVerdad("#opinar-btn");
  const focoAlAbrir = await ev(`window.__foco()`);
  await hasta(abierto, 200);
  await ev(`document.getElementById("opinar-enviar").focus()`);
  await tecla("Tab");
  const trasTabDesdeElUltimo = await ev(`window.__foco()`);
  await tecla("Tab", { shift: true });
  const trasShiftTabDesdeElPrimero = await ev(`window.__foco()`);
  await tecla("Escape");
  const focoAlCerrarConEsc = await ev(`window.__foco()`);
  const cerroConEsc = await hasta(cerrado, 200);
  await clicDeVerdad("#opinar-btn");
  await hasta(abierto, 200);
  await clicDeVerdad("#opinar-cancelar");
  const focoAlCancelar = await ev(`window.__foco()`);
  const cerroConCancelar = await hasta(cerrado, 200);
  await clicDeVerdad("#opinar-btn");
  await hasta(abierto, 200);
  // Un punto del fondo lejos de la caja (arriba a la izquierda).
  for (const type of ["mousePressed", "mouseReleased"]) {
    await cdp("Input.dispatchMouseEvent", { type, x: 30, y: 30, button: "left", buttons: 1, clickCount: 1 });
  }
  const cerroConElFondo = await hasta(cerrado, 200);
  await paso("foco", async () => ({
    focoAlAbrir, trasTabDesdeElUltimo, trasShiftTabDesdeElPrimero,
    focoAlCerrarConEsc, cerroConEsc, focoAlCancelar, cerroConCancelar, cerroConElFondo,
  }));

  // ── 15 · Nace del botón y vuelve a él (escritorio) ─────────────────────
  const animar = async () => {
    await ev(`document.getElementById("opinar-btn").click()`);
    const alAbrir = await ev(`window.__cuadro(0)`);
    const abrio = await hasta(abierto, 200);
    const yaAbierto = await ev(`({
      clip: getComputedStyle(document.getElementById("opinar-caja")).clipPath,
      animaciones: document.getElementById("opinar-caja").getAnimations().length,
      caja: window.__rect(document.getElementById("opinar-caja")),
      ancho: innerWidth, alto: innerHeight,
      scrollHorizontal: document.getElementById("opinar-caja").scrollWidth >
                        document.getElementById("opinar-caja").clientWidth,
      columnasDeTarjetas: getComputedStyle(document.querySelector(".opinar-tarjetas"))
                          .gridTemplateColumns.split(" ").length,
      pie: window.__rect(document.querySelector(".opinar-pie")),
      enviar: window.__rect(document.getElementById("opinar-enviar")),
    })`);
    await ev(`document.getElementById("opinar-cancelar").click()`);
    const alCerrar = await ev(`window.__cuadro(1)`);
    const cerro = await hasta(cerrado, 200);
    return { alAbrir, abrio, yaAbierto, alCerrar, cerro };
  };
  await paso("animacion", animar);

  // ── 16 · Tema oscuro ───────────────────────────────────────────────────
  await ev(`document.documentElement.dataset.tema = "oscuro"`);
  await ev(`document.getElementById("opinar-btn").click()`);
  await hasta(abierto, 200);
  await paso("oscuro", async () => ev(`(() => {
    const cs = (s) => getComputedStyle(document.querySelector(s));
    return {
      papel: cs("#opinar-caja").backgroundColor,
      tinta: cs("#opinar-titulo").color,
      bajada: cs("#opinar-bajada").color,
      enviarFondo: cs("#opinar-enviar").backgroundColor,
      enviarTinta: cs("#opinar-enviar").color,
      botonFondo: cs("#opinar-btn").backgroundColor,
      botonTinta: cs("#opinar-btn").color,
      tarjetaElegida: cs(".opinar-tipo:has(input:checked)").backgroundColor,
    };
  })()`));
  await ev(`document.getElementById("opinar-cancelar").click()`);
  await hasta(cerrado, 200);
  await ev(`document.documentElement.dataset.tema = "claro"`);

  // ── 17 · Teléfono de 400 px: pantalla completa, desde el botón ─────────
  await cdp("Emulation.setDeviceMetricsOverride",
    { width: 400, height: 800, deviceScaleFactor: 1, mobile: true });
  await hasta(`innerWidth === 400`, 100);
  await dormir(150);
  await paso("telefono", animar);
  await ev(`document.getElementById("opinar-btn").click()`);
  await hasta(abierto, 200);
  await ev(`window.__escribir("", null)`);
  await ev(`window.__enviar()`);
  await dormir(200);
  await paso("telefonoVacio", async () => ({
    avisoALaVista: await ev(`window.__avisoALaVista()`),
    enviados: await ev(`window.__enviados.length`),
  }));
  await ev(`document.getElementById("opinar-cancelar").click()`);
  await hasta(cerrado, 200);
  await cdp("Emulation.clearDeviceMetricsOverride");
  await hasta(`innerWidth === 1280`, 100);

  // ── 17b · 360 px: ni el título ni la cabecera quedan por debajo ───────
  await cdp("Emulation.setDeviceMetricsOverride",
    { width: 360, height: 800, deviceScaleFactor: 1, mobile: true });
  await hasta(`innerWidth === 360`, 100);
  await dormir(150);
  await ev(`document.getElementById("opinar-btn").click()`);
  await hasta(abierto, 200);
  await dormir(500);
  await paso("a360", async () => ev(`(() => {
    const dentro = (x, y) => {
      const e = document.elementFromPoint(x, y);
      return !!(e && e.closest("#opinar"));
    };
    const t = document.getElementById("opinar-titulo").getBoundingClientRect();
    const m = document.querySelector(".cabecera").getBoundingClientRect();
    const g = document.querySelector(".cabecera button, .cabecera a");
    const b = g && g.getBoundingClientRect();
    const quien = (x, y) => { const e = document.elementFromPoint(x, y); return e ? e.tagName + "." + e.className : null; };
    return {
      tituloTop: Math.round(t.top), cabeceraBottom: Math.round(m.bottom),
      tituloSeToca: dentro(t.left + 20, t.top + t.height / 2),
      tituloEsElTitulo: (document.elementFromPoint(t.left + 20, t.top + t.height / 2) || {}).id === "opinar-titulo",
      cabeceraTapada: dentro(180, 10),
      botonDeLaCabeceraTapado: b ? dentro(b.left + b.width / 2, b.top + b.height / 2) : null,
      quienEnElTitulo: quien(t.left + 20, t.top + t.height / 2),
    };
  })()`));
  await ev(`document.getElementById("opinar-cancelar").click()`);
  await hasta(cerrado, 200);
  await cdp("Emulation.clearDeviceMetricsOverride");
  await hasta(`innerWidth === 1280`, 100);

  // ── 18 · prefers-reduced-motion: fundido, sin movimiento ───────────────
  await cdp("Emulation.setEmulatedMedia",
    { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
  await paso("sinMovimiento", animar);
  await cdp("Emulation.setEmulatedMedia", { features: [] });

  // ── 19 · Una captura que no entra en el tope ni reducida ─────────────
  await ev(`window.__ponerCaptura("enorme")`);
  await ev(`document.getElementById("opinar-btn").click()`);
  await hasta(abierto, 200);
  await ev(`window.__capturar()`);
  await hasta(`document.getElementById("opinar-aviso").textContent.length > 0 &&
    !document.getElementById("opinar-tomar").disabled`, 600);
  await paso("capturaEnorme", async () => ({
    ...(await ev(`window.__estadoDelFormulario()`)),
    pistas: await ev(`window.__pistasVivas()`),
    enviados: await ev(`window.__enviados.length`),
  }));
  await ev(`document.getElementById("opinar-cancelar").click()`);
  await hasta(cerrado, 200);

  salida.totalEnviado = await ev(`window.__enviados.length`);
  process.stdout.write(JSON.stringify(salida, null, 1));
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
