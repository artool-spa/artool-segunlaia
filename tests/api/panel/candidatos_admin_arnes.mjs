/* Los candidatos a publicar en la grilla del panel interno, MIRADOS en Chrome.
 *
 *   node candidatos_admin_arnes.mjs <url-del-panel> <chrome> <rubro-sin-marca> <rubro-publicado> <rubro-candidato> [--capturas <dir>]
 *
 * Con una cuenta de Administración: elige el rubro sin marca con un clic de
 * verdad (CDP), lo marca como candidato con el botón de la tarjeta, lo quita,
 * abre el modal de «Pasar a producción», lo cancela y lo confirma. Con una
 * cuenta sin Administración solo mira que no haya botones y que el servidor
 * rechace la escritura forzada desde la página. Imprime JSON; quien asevera es
 * `test_candidatos_admin_navegador.py`.
 */
import { writeFileSync } from "node:fs";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const [url, chrome, sinMarca, publicado, F_UCID] = process.argv.slice(2, 7);
const iCap = process.argv.indexOf("--capturas");
const iEsc = process.argv.indexOf("--escena");
const escena = iEsc > 0 ? process.argv[iEsc + 1] : null;
const dirCapturas = iCap > 0 ? process.argv[iCap + 1] : null;

const perfil = perfilTemporal("candidatos-admin");
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=1366,900", "--remote-debugging-port=0", `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1", "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] });
const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

async function main() {
  const p = await esperarPuerto(perfil, proc);
  const pags = await (await fetch(`http://127.0.0.1:${p}/json`)).json();
  const ws = new WebSocket(pags.find((x) => x.type === "page").webSocketDebuggerUrl);
  await new Promise((r, e) => { ws.addEventListener("open", r); ws.addEventListener("error", e); });
  const origen = new URL(url).origin;
  let n = 0;
  const pend = new Map();
  const errores = [];
  const posts = [];
  ws.addEventListener("message", (ev) => {
    const m = JSON.parse(ev.data);
    if (m.id && pend.has(m.id)) { pend.get(m.id)(m); pend.delete(m.id); }
    if (m.method === "Runtime.exceptionThrown") errores.push(m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text);
    if (m.method === "Runtime.consoleAPICalled" && m.params.type === "error") errores.push("console.error: " + m.params.args.map((a) => a.value ?? a.description).join(" "));
    if (m.method === "Network.requestWillBeSent" && m.params.request.method === "POST") {
      const u = m.params.request.url;
      if (u.startsWith(origen + "/")) posts.push(u.slice(origen.length));
    }
  });
  const cdp = (method, params = {}) => new Promise((ok) => { const id = ++n; pend.set(id, ok); ws.send(JSON.stringify({ id, method, params })); });
  const evaluar = async (expr) => {
    const r = await cdp("Runtime.evaluate", { expression: expr, returnByValue: true, awaitPromise: true });
    if (r.result?.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails).slice(0, 2000));
    return r.result.result.value;
  };
  const esperar = async (expr, ms = 20000) => {
    const fin = Date.now() + ms;
    while (Date.now() < fin) { if (await evaluar(`!!(${expr})`)) return true; await dormir(80); }
    return false;
  };
  const captura = async (nombre) => {
    if (!dirCapturas) return;
    const s = await cdp("Page.captureScreenshot", { format: "png" });
    writeFileSync(join(dirCapturas, `${nombre}.png`), Buffer.from(s.result.data, "base64"));
  };
  /* Un clic de verdad en el centro del elemento (detail 1), no `el.click()`. */
  const clic = async (selector) => {
    const c = await evaluar(`(() => { const e = document.querySelector(${JSON.stringify(selector)});
      if (!e) return null; e.scrollIntoView({ block: "center" }); const r = e.getBoundingClientRect();
      return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; })()`);
    if (!c) throw new Error(`no está: ${selector}`);
    for (const type of ["mousePressed", "mouseReleased"]) {
      await cdp("Input.dispatchMouseEvent", { type, x: c.x, y: c.y, button: "left", clickCount: 1 });
    }
  };
  const visible = (sel) => `(() => { const e = document.querySelector(${JSON.stringify(sel)});
    return !!e && getComputedStyle(e).display !== "none" && e.getClientRects().length > 0; })()`;
  const q = (sel) => `document.querySelector(${JSON.stringify(sel)})`;
  const fila = (cid) => `#vista .cg-fila[data-categoria="${cid}"]`;
  const chip = (cid) => `#vista .cg-item:has(> ${fila(cid).replace("#vista ", "")}) .cg-cand-accion:not(.cg-despub-accion)`;
  const despub = (cid) => `#vista .cg-item:has(> ${fila(cid).replace("#vista ", "")}) .cg-despub-accion`;
  const estado = () => evaluar(`(() => {
    const b = document.querySelector("#vista .cg-a-produccion");
    const barra = document.querySelector("#vista .cg-barra-pub");
    const ley = document.querySelector("#vista .cg-marcas");
    return {
      boton: b ? { texto: b.textContent, deshabilitado: b.disabled } : null,
      chips: [...document.querySelectorAll("#vista .cg-cand-accion:not(.cg-despub-accion)")].map((c) => c.closest(".cg-item").querySelector(".cg-fila").dataset.categoria),
      candidatos: [...document.querySelectorAll("#vista .cg-fila.cg-candidato")].map((f) => f.dataset.categoria),
      leyenda: ley ? [...ley.querySelectorAll("li")].map((x) => x.textContent) : [],
      aviso: (document.querySelector("#vista .cg-pub-aviso") || {}).textContent || "",
      /* Leyenda y botón en la misma fila: sus centros a la misma altura (±6 px). */
      misma_altura: (() => { if (!b || !ley) return null; const a = ley.getBoundingClientRect(), c = b.getBoundingClientRect();
        return Math.abs((a.top + a.bottom) / 2 - (c.top + c.bottom) / 2) <= 6 && c.left > a.right; })(),
      boton_a_la_derecha: (() => { if (!b || !barra) return null; const r = barra.getBoundingClientRect(), c = b.getBoundingClientRect();
        return Math.abs(r.right - c.right) <= 2; })(),
    };
  })()`);

  await cdp("Page.enable");
  await cdp("Runtime.enable");
  await cdp("Network.enable");
  await cdp("Emulation.setEmulatedMedia", { features: [{ name: "prefers-reduced-motion", value: "reduce" }] });
  await cdp("Emulation.setDeviceMetricsOverride", { width: 1280, height: 900, deviceScaleFactor: 1, mobile: false });
  await cdp("Page.navigate", { url });
  const salida = { lista: await esperar(`${q(fila(sinMarca))}`) };
  await dormir(400);
  salida.inicial = await estado();
  salida.chipVisibleSinElegir = await evaluar(visible(chip(sinMarca)));
  await captura("1-inicial");
  /* `--solo-retomar`: solo cómo queda el botón al cargar con una solicitud
   * en curso (la siembra el test). */
  if (process.argv.includes("--solo-retomar")) {
    await dormir(800);
    salida.retomado = await estado();
    salida.retomadoVerde = await evaluar(`!!document.querySelector("#vista .cg-a-produccion.cg-listo")`);
    salida.despubEnPagina = await evaluar(`document.querySelectorAll("#vista .cg-despub-accion").length`);
    salida.posts = posts;
    salida.errores = errores;
    process.stdout.write(JSON.stringify(salida));
    ws.close();
    return;
  }

  if (escena === "tope") {
    /* Nadie avanza la solicitud: pasado el tope, la pantalla se rinde. */
    await clic("#vista .cg-a-produccion");
    salida.rendido = await esperar(`/no respondió/.test((document.querySelector("#vista .cg-pub-aviso") || {}).textContent || "")`, 25000);
    await dormir(500);
    salida.trasRendirse = await estado();
    salida.posts = posts;
    salida.errores = errores;
    process.stdout.write(JSON.stringify(salida));
    ws.close();
    return;
  }

  if (escena && escena.startsWith("resincronizar:")) {
    /* Otra sesión quita un candidato (la página no se entera); al marcar
     * otro rubro aquí, la respuesta trae la lista completa y la grilla
     * entera se pone al día. */
    const otro = escena.split(":")[1];
    const base = url.replace(/\/panel$/, "");
    salida.cambioAjeno = await evaluar(`fetch(${JSON.stringify(base)} + "/api/rubros/candidatos/${otro}", {
      method: "POST", headers: { Authorization: "Bearer local", "Content-Type": "application/json" },
      body: JSON.stringify({ candidato: false }) }).then((r) => r.status)`);
    salida.antesDeMarcar = await estado();
    await clic(fila(sinMarca));
    await esperar(visible(chip(sinMarca)), 3000);
    await clic(chip(sinMarca));
    salida.marcado = await esperar(`${q(fila(sinMarca))}.classList.contains("cg-candidato")`);
    await dormir(200);
    salida.trasMarcar = await estado();
    salida.chipDelOtro = await evaluar(`(document.querySelector(${JSON.stringify(chip(otro))}) || {}).textContent || null`);
    salida.errores = errores;
    process.stdout.write(JSON.stringify(salida));
    ws.close();
    return;
  }

  if (salida.inicial.boton) {
    /* Elegir la tarjeta (primer clic): aparece su botón. */
    await clic(fila(sinMarca));
    salida.chipVisibleAlElegir = await esperar(visible(chip(sinMarca)), 3000);
    salida.chipTexto = await evaluar(`document.querySelector(${JSON.stringify(chip(sinMarca))}).textContent`);
    salida.sigueEnLaGrilla = await evaluar(`!!document.querySelector("#vista .cg-lista")`);
    await captura("2-elegido");
    /* Soltar la elegida: Escape, y un clic fuera de las tarjetas. Un clic
     * en su botón no la suelta. */
    const elegida = () => evaluar(`(() => { const f = ${q(fila(sinMarca))};
      return { marcada: f.classList.contains("marcada") && f.closest(".cg-item").classList.contains("marcada"),
               pulsada: f.getAttribute("aria-pressed"), chip: ${visible(chip(sinMarca))} }; })()`);
    const tecla = async (key) => {
      for (const type of ["keyDown", "keyUp"]) await cdp("Input.dispatchKeyEvent", { type, key, code: key, windowsVirtualKeyCode: 27 });
    };
    const clicEn = async (x, y) => {
      for (const type of ["mousePressed", "mouseReleased"]) {
        await cdp("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1 });
      }
    };
    salida.soltar = { antes: await elegida() };
    await tecla("Escape");
    await dormir(150);
    salida.soltar.trasEscape = await elegida();
    await clic(fila(sinMarca));
    await esperar(visible(chip(sinMarca)), 3000);
    salida.soltar.reelegida = await elegida();
    /* Un clic en el pie de la página, lejos de las tarjetas. */
    const pie = await evaluar(`(() => { const r = document.querySelector("footer").getBoundingClientRect();
      return { x: r.left + 20, y: r.top + r.height / 2 }; })()`);
    await clicEn(pie.x, pie.y);
    await dormir(150);
    salida.soltar.trasClicFuera = await elegida();
    salida.soltar.sigueEnLaGrilla = await evaluar(`!!document.querySelector("#vista .cg-lista")`);
    await clic(fila(sinMarca));
    await esperar(visible(chip(sinMarca)), 3000);
    /* Marcar. */
    await clic(chip(sinMarca));
    salida.marcado = await esperar(`${q(fila(sinMarca))}.classList.contains("cg-candidato")`);
    salida.trasMarcar = await estado();
    salida.chipTrasMarcar = await evaluar(`document.querySelector(${JSON.stringify(chip(sinMarca))}).textContent`);
    salida.soltar.trasClicEnSuBoton = await elegida();
    await captura("3-marcado");
    /* Quitar. */
    await clic(chip(sinMarca));
    salida.quitado = await esperar(`!${q(fila(sinMarca))}.classList.contains("cg-candidato")`);
    salida.trasQuitar = await estado();
    /* Preparar: el botón pide la revisión y queda deshabilitado, con su
     * indicador. El promotor falso del servidor la deja lista en la
     * siguiente consulta (≤ 5 s): el botón se pone verde. */
    const boton = "#vista .cg-a-produccion";
    const textoBoton = `(document.querySelector(${JSON.stringify(boton)}) || {}).textContent`;
    salida.inicialBoton = await evaluar(textoBoton);
    await clic(boton);
    salida.preparando = await esperar(`${textoBoton} === "Preparando…" && document.querySelector(${JSON.stringify(boton)}).disabled
      && !!document.querySelector("${boton} .cg-cargando")`, 4000);
    await captura("4-preparando");
    salida.listo = await esperar(`${textoBoton} === "⚠Pasar a producción" && !document.querySelector(${JSON.stringify(boton)}).disabled`, 15000);
    salida.listoVerde = await evaluar(`document.querySelector(${JSON.stringify(boton)}).classList.contains("cg-listo")`);
    await captura("5-listo");
    /* La advertencia: cancelar no confirma nada. */
    await clic(boton);
    salida.modal = await esperar(`document.querySelector("dialog.cg-dlg[open]")`, 3000);
    salida.modalContenido = await evaluar(`(() => { const d = document.querySelector("dialog.cg-dlg");
      return { titulo: d.querySelector(".cg-dlg-titulo").textContent, texto: d.querySelector(".cg-dlg-texto").textContent,
        rubros: [...d.querySelectorAll(".cg-dlg-lista li")].map((x) => x.textContent),
        resumen: [...d.querySelectorAll(".cg-dlg-resumen li")].map((x) => x.textContent),
        notas: [...d.querySelectorAll(".cg-dlg-nota")].map((x) => x.textContent),
        /* El orden de los bloques del modal y el aviso de que quedará público. */
        bloques: [...d.children].map((x) => x.className.split(" ")[0]),
        publico: (d.querySelector(".cg-dlg-publico") || {}).textContent || null,
        publicoColor: (() => { const p = d.querySelector(".cg-dlg-publico"), t = d.querySelector(".cg-dlg-texto");
          return p && t ? getComputedStyle(p).color === getComputedStyle(t).color : null; })(),
        botones: [...d.querySelectorAll("button")].map((x) => x.textContent) }; })()`);
    await captura("6-advertencia");
    await clic("dialog.cg-dlg .cg-dlg-cancelar");
    salida.modalCerrado = await esperar(`!document.querySelector("dialog.cg-dlg")`, 3000);
    salida.sigueListo = await evaluar(`${textoBoton} === "⚠Pasar a producción"`);
    salida.postsTrasCancelar = posts.filter((x) => x.includes("/confirmar")).length;
    /* Confirmar: «Pasando a producción…» y, publicada, la grilla se recarga
     * con el rubro publicado. */
    await clic(boton);
    await esperar(`document.querySelector("dialog.cg-dlg[open]")`, 3000);
    await clic("dialog.cg-dlg .cg-dlg-si");
    salida.pasando = await esperar(`!document.querySelector("dialog.cg-dlg") && ${textoBoton} === "Pasando a producción…"`, 4000);
    await captura("7-pasando");
    salida.recargada = await esperar(`!!document.querySelector(${JSON.stringify(fila(sinMarca))})
      && document.querySelector(${JSON.stringify(fila(F_UCID))}).dataset.publicacion === "publicado"`, 20000);
    await dormir(400);
    salida.trasPublicar = await estado();
    salida.confirmado = salida.recargada;
    await captura("8-publicada");
    /* Sin candidatos, el botón queda deshabilitado. */
    salida.sinCandidatos = await estado();
    /* Una tarjeta publicada no ofrece «Marcar como candidato». */
    salida.publicadoSinChip = await evaluar(`!document.querySelector(${JSON.stringify(chip(publicado))})`);
    /* Despublicar: la etiqueta de la tarjeta publicada, su advertencia y,
     * confirmada, la tarjeta vuelve a no publicada. */
    await clic(fila(publicado));
    salida.despubVisible = await esperar(visible(despub(publicado)), 3000);
    salida.despubTexto = await evaluar(`document.querySelector(${JSON.stringify(despub(publicado))}).textContent`);
    await captura("9-despublicar");
    await clic(despub(publicado));
    salida.modalDespub = await esperar(`document.querySelector("dialog.cg-dlg[open]")`, 3000);
    salida.modalDespubContenido = await evaluar(`(() => { const d = document.querySelector("dialog.cg-dlg");
      return { titulo: d.querySelector(".cg-dlg-titulo").textContent,
        texto: (d.querySelector(".cg-dlg-publico") || {}).textContent || null,
        botones: [...d.querySelectorAll("button")].map((x) => x.textContent) }; })()`);
    await captura("10-advertencia-despublicar");
    await clic("dialog.cg-dlg .cg-dlg-cancelar");
    await esperar(`!document.querySelector("dialog.cg-dlg")`, 3000);
    salida.despubTrasCancelar = posts.filter((x) => x.includes("despublicaciones")).length;
    /* La tarjeta sigue elegida: un segundo clic en ella entraría al rubro. */
    await esperar(visible(despub(publicado)), 3000);
    await clic(despub(publicado));
    await esperar(`document.querySelector("dialog.cg-dlg[open]")`, 3000);
    await clic("dialog.cg-dlg .cg-dlg-si");
    salida.despublicando = await esperar(`/Despublicando/.test((document.querySelector(${JSON.stringify(despub(publicado))}) || {}).textContent || "")`, 4000);
    salida.despublicada = await esperar(`!!document.querySelector(${JSON.stringify(fila(publicado))})
      && !document.querySelector(${JSON.stringify(fila(publicado))}).dataset.publicacion`, 20000);
    await dormir(400);
    salida.trasDespublicar = await estado();
    await captura("11-despublicada");
    /* Tema oscuro y teléfono, solo para las capturas. */
    if (dirCapturas) {
      await evaluar(`window.temaPanel ? window.temaPanel.elegir("oscuro") : document.documentElement.setAttribute("data-tema", "oscuro")`);
      await dormir(200);
      await captura("6-oscuro");
      await cdp("Emulation.setDeviceMetricsOverride", { width: 390, height: 844, deviceScaleFactor: 1, mobile: true });
      await dormir(300);
      await evaluar(`window.scrollTo(0, 0)`);
      await captura("7-telefono-oscuro");
    }
    salida.desborde = await evaluar("document.documentElement.scrollWidth - window.innerWidth");
  } else {
    /* Sin Administración: elegir la tarjeta no muestra nada, y la escritura
     * forzada desde la página la rechaza el servidor. */
    await clic(fila(sinMarca));
    await dormir(300);
    salida.chipsTrasElegir = await evaluar(`document.querySelectorAll("#vista .cg-cand-accion").length`);
    const base = url.replace(/\/panel$/, "");
    salida.forzado = await evaluar(`(async () => {
      const h = { Authorization: "Bearer local", "Content-Type": "application/json" };
      const a = await fetch(${JSON.stringify(base)} + "/api/rubros/candidatos/${sinMarca}", { method: "POST", headers: h, body: JSON.stringify({ candidato: true }) });
      const b = await fetch(${JSON.stringify(base)} + "/api/rubros/solicitudes-de-publicacion", { method: "POST", headers: h, body: "{}" });
      return [a.status, b.status]; })()`);
  }
  if (salida.publicadoSinChip === undefined) {
    salida.publicadoSinChip = await evaluar(`!document.querySelector(${JSON.stringify(chip(publicado))})`);
  }
  salida.despubSinAdmin = await evaluar(`document.querySelectorAll("#vista .cg-despub-accion").length`);
  salida.posts = posts;
  salida.errores = errores;
  process.stdout.write(JSON.stringify(salida));
  ws.close();
}

/* Chrome no sobrevive al arnés: `lanzarChrome` lo cierra al salir, por señal o por error. */
main().catch((e) => { process.stderr.write(String(e && e.stack || e)); process.exitCode = 1; })
  .finally(() => { try { proc.kill("SIGKILL"); } catch { /* ya terminó */ } });
