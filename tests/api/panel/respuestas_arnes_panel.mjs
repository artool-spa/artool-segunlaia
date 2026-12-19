/* Mira la página de las respuestas de una marca en un navegador de verdad.
 *
 * El panel corre con su servidor real y el store de ejemplo; los dos
 * endpoints de las respuestas los contesta `respuestas_stub.mjs` en la red
 * (ver su encabezado). Imprime JSON por stdout; quien asevera es pytest.
 *
 *   node respuestas_arnes_panel.mjs <url-artool> <url-invitado> <chrome> <marca> <comparada> [--capturas dir]
 *
 * Mira: la sección de entrada en la ficha (antes del separador de la zona
 * privada o al final, y oculta al comparar); los selectores (plataformas en
 * su orden, la deshabilitada con su nota, los grupos de preguntas, el perfil
 * solo donde hay perfiles); las corridas (rótulo, flechas, teclado y
 * deslizamiento); los avisos (no nombra, sin respuesta, cargando, error del
 * servidor, enlace roto); la dirección de ida y de vuelta; y el ancho a
 * 390 px.
 */
import { mkdtempSync, rmSync, mkdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";
import { instalar } from "./respuestas_stub.mjs";

const [urlArtool, urlInvitado, chrome, marca, comparada] = process.argv.slice(2, 7);
const iCap = process.argv.indexOf("--capturas");
const dirCapturas = iCap > 0 ? process.argv[iCap + 1] : null;

const perfil = perfilTemporal("respuestas-panel");
/* Igual que la ficha: el Chrome de CI no tiene mouse y responde «hover: none»;
 * `FICHA_PUNTERO=ninguno` lo reproduce. */
const PUNTERO = process.env.FICHA_PUNTERO === "ninguno"
  ? "primaryHoverType=1,availableHoverTypes=1,primaryPointerType=1,availablePointerTypes=1"
  : "primaryHoverType=2,availableHoverTypes=2,primaryPointerType=4,availablePointerTypes=4";
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=1280,900", "--remote-debugging-port=0", `--blink-settings=${PUNTERO}`,
  `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
  "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] });

const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

/* Lo que se lee de la página de respuestas, en una sola mirada. */
const PAGINA = `(() => {
  const v = document.getElementById("vista");
  const r = v.querySelector(".rsp");
  const visible = (n) => !!n && n.getClientRects().length > 0 && getComputedStyle(n).visibility !== "hidden";
  const sel = r ? r.querySelector("#rsp-pregunta") : null;
  const pista = r ? r.querySelector(".rsp-pista") : null;
  const actual = pista && pista.clientWidth ? Math.round(pista.scrollLeft / pista.clientWidth) : 0;
  return {
    hash: location.hash,
    hay: !!r,
    migas: [...document.querySelectorAll("#migas > :not(.sep)")].map((n) => n.textContent.trim()),
    vacio: (v.querySelector(":scope > .vacio") || {}).textContent || "",
    notas: [...v.querySelectorAll(":scope > p.nota")].map((n) => n.textContent),
    titulo: r ? (r.querySelector(".rsp-cab h2") || {}).textContent : null,
    plataformas: r ? [...r.querySelectorAll(".rsp-plat")].map((b) => ({
      id: b.dataset.plataforma, nombre: b.querySelector(".rsp-plat-nom").textContent,
      deshabilitada: b.disabled, elegida: b.getAttribute("aria-pressed") === "true",
      nota: visible(b.querySelector(".rsp-plat-nota")) ? b.querySelector(".rsp-plat-nota").textContent : null,
      icono: (b.querySelector("svg use") || { getAttribute: () => null }).getAttribute("href"),
    })) : [],
    grupos: sel ? [...sel.querySelectorAll("optgroup")].map((g) => ({ rotulo: g.label,
      opciones: [...g.querySelectorAll("option")].map((o) => ({ id: o.value, texto: o.textContent })) })) : [],
    pregunta: sel ? sel.value : null,
    perfiles: r && visible(r.querySelector(".rsp-perfiles")) ? [...r.querySelectorAll(".rsp-perfil")].map((b) => ({
      id: b.dataset.perfil, nombre: b.textContent, elegido: b.getAttribute("aria-pressed") === "true" })) : null,
    cargando: !!(r && r.querySelector(".rsp-zona .rsp-cargando")),
    tapada: !!(window.precarga && window.precarga.visible()),
    error: r && r.querySelector(".rsp-error") ? r.querySelector(".rsp-error").textContent : null,
    sinRespuesta: r && r.querySelector(".rsp-vacio") ? r.querySelector(".rsp-vacio").textContent : null,
    cuenta: r && visible(r.querySelector(".rsp-cuenta")) ? r.querySelector(".rsp-cuenta").textContent : null,
    flechas: r ? [...r.querySelectorAll(".rsp-flecha")].filter(visible).map((b) => ({ texto: b.textContent, deshabilitada: b.disabled })) : [],
    tarjetas: r ? [...r.querySelectorAll(".rsp-tarjeta")].map((t) => ({
      firma: (t.querySelector(".rsp-texto").textContent.match(/firma:[a-z_]+\\|[0-9.]+\\|[a-z-]+\\|[0-9]/) || [null])[0],
      pregunta: t.querySelector(".rsp-pregunta").textContent,
      meta: t.querySelector(".rsp-meta").textContent,
      aviso: t.querySelector(".rsp-aviso") ? t.querySelector(".rsp-aviso").textContent : null,
      texto: t.textContent,
      marcas: [...t.querySelectorAll(".rsp-texto mark")].map((m) => m.textContent),
    })) : [],
    actual,
    tarjetaVisible: pista ? (() => {
      const p = pista.getBoundingClientRect();
      const t = [...pista.querySelectorAll(".rsp-tarjeta")].findIndex((x) => Math.abs(x.getBoundingClientRect().left - p.left) < 2);
      return t;
    })() : null,
    texto: v.textContent,
    ancho: { pagina: document.documentElement.scrollWidth, ventana: window.innerWidth },
    columnasPlat: r ? getComputedStyle(r.querySelector(".rsp-plat-lista")).gridTemplateColumns.split(" ").length : 0,
    letraTexto: r && r.querySelector(".rsp-texto") ? getComputedStyle(r.querySelector(".rsp-texto")).fontFamily : null,
  };
})()`;

/* Lo que se sale de la ventana sin estar dentro de un contenedor que
 * desplaza por su cuenta (la pista de corridas lo es, a propósito). */
const DESBORDES = `(() => {
  const w = window.innerWidth;
  const raiz = document.getElementById("vista");
  const dentroDeScroll = (n) => {
    for (let p = n.parentElement; p && p !== raiz; p = p.parentElement) {
      const o = getComputedStyle(p).overflowX;
      if (o === "auto" || o === "scroll" || o === "hidden") return true;
    }
    return false;
  };
  return [...raiz.querySelectorAll("*")].filter((n) => {
    if (n.closest("svg") && n.tagName !== "svg") return false;
    const r = n.getBoundingClientRect();
    return r.width > 0 && (r.right > w + 1 || r.left < -1) && !dentroDeScroll(n);
  }).slice(0, 5).map((n) => n.tagName + "." + n.className);
})()`;

/* La sección de entrada en la ficha y su lugar. */
const ENTRADA = `(() => {
  const f = document.querySelector("#vista .ficha");
  if (!f) return null;
  const e = f.querySelector(".rsp-entrada");
  const zona = f.querySelector(".zona");
  const hijos = [...f.children];
  return {
    hay: !!e,
    visible: !!e && !e.hidden && e.getClientRects().length > 0,
    titulo: e ? e.querySelector("h2").textContent : null,
    bajada: e ? e.querySelector(".sec-cab p").textContent : null,
    boton: e ? e.querySelector("button").textContent : null,
    indice: e ? hijos.indexOf(e) : -1,
    indiceZona: zona ? hijos.indexOf(zona) : -1,
    justoAntesDeLaZona: !!zona && zona.previousElementSibling === e,
    ultima: f.lastElementChild === e,
    hijos: hijos.length,
  };
})()`;

async function main() {
  const p = await esperarPuerto(perfil, proc);
  const info = await (await fetch(`http://127.0.0.1:${p}/json/list`)).json();
  const ws = new WebSocket(info.find((t) => t.type === "page").webSocketDebuggerUrl);
  await new Promise((ok, mal) => { ws.onopen = ok; ws.onerror = mal; });
  let n = 0;
  const pend = new Map();
  let alEvento = () => {};
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pend.has(msg.id)) { pend.get(msg.id)(msg); pend.delete(msg.id); } else alEvento(msg);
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
  const esperar = async (expr, tope = 150) => {
    for (let i = 0; i < tope; i++) {
      if (await evaluar(expr).catch(() => false)) return true;
      await dormir(50);
    }
    return false;
  };
  await cdp("Page.enable");
  await cdp("Runtime.enable");

  /* El nombre y el rubro los toma el stub del propio panel, para que el
   * catálogo nombre a la misma marca que la ficha. */
  const estado = { artool: true, pedidos: [] };
  const marcaDe = async (base) => {
    const d = await (await fetch(`${base.replace(/\/panel$/, "")}/api/marca/${marca}`, { headers: { Authorization: "Bearer x" } })).json();
    return { bid: marca, nombre: d.nombre, category_id: d.category_id, categoria: d.categoria, rubro: d.categoria.nombre.toLowerCase() };
  };
  const mArtool = await marcaDe(urlArtool);
  /* `RESPUESTAS_SIN_STUB=1`: contra un servidor que ya tiene los endpoints. */
  const responder = process.env.RESPUESTAS_SIN_STUB === "1" ? () => {} : await instalar(cdp, mArtool, estado);
  /* Todo error de la página queda registrado: un `console.error` o una
   * excepción que nadie declaró reprueba (lo asevera pytest). */
  const errores = [];
  alEvento = (msg) => {
    if (msg.method === "Runtime.exceptionThrown") errores.push(msg.params.exceptionDetails.exception?.description || msg.params.exceptionDetails.text);
    else if (msg.method === "Runtime.consoleAPICalled" && msg.params.type === "error") errores.push(msg.params.args.map((a) => a.value ?? a.description).join(" "));
    else responder(msg);
  };

  /* Un documento nuevo en esta dirección (paso por about:blank: un cambio
   * de solo-fragmento no recarga). */
  const pegar = async (url) => {
    await cdp("Page.navigate", { url: "about:blank" });
    await dormir(60);
    await cdp("Page.navigate", { url });
  };
  const LISTA = `(() => { const v = document.getElementById("vista"); if (!v) return false;
    return !v.querySelector(".cargando, .rsp-cargando") && (!!v.querySelector(".rsp-tarjeta, .rsp-vacio, .rsp-error") || !!v.querySelector(":scope > .vacio")); })()`;
  const leer = async () => evaluar(PAGINA);
  const pegarRespuestas = async (base, consulta = "") => {
    await pegar(`${base}#/marca/${marca}/respuestas${consulta}`);
    await esperar(LISTA);
    await dormir(80);
    return leer();
  };
  const tras = async (accion) => {
    await evaluar(accion);
    await dormir(30);
    await esperar(LISTA);
    await dormir(80);
    return leer();
  };
  const ancho = async (w) => {
    await cdp("Emulation.setDeviceMetricsOverride", { width: w, height: 900, deviceScaleFactor: 1, mobile: w < 600 });
    await dormir(200);
  };
  const captura = async (nombre) => {
    if (!dirCapturas) return null;
    /* Sin el aviso de cookies encima y con la precarga ya retirada. */
    await evaluar(`(() => { const b = [...document.querySelectorAll('[role="dialog"].ck button')].find((x) => /Rechazar/.test(x.textContent)); if (b) b.click(); })()`);
    await esperar(`!(window.precarga && window.precarga.visible())`);
    await dormir(700);
    mkdirSync(dirCapturas, { recursive: true });
    const alto = await evaluar(`Math.ceil(document.documentElement.scrollHeight)`);
    const w = await evaluar(`window.innerWidth`);
    const r = await cdp("Page.captureScreenshot", { format: "png", captureBeyondViewport: true,
      clip: { x: 0, y: 0, width: w, height: alto, scale: 1 } });
    const ruta = join(dirCapturas, nombre);
    writeFileSync(ruta, Buffer.from(r.result.data, "base64"));
    return ruta;
  };
  const tecla = async (key) => {
    const code = key;
    const vk = key === "ArrowLeft" ? 37 : 39;
    await cdp("Input.dispatchKeyEvent", { type: "rawKeyDown", key, code, windowsVirtualKeyCode: vk });
    await cdp("Input.dispatchKeyEvent", { type: "keyUp", key, code, windowsVirtualKeyCode: vk });
    await dormir(700);
    return leer();
  };
  const elegirPregunta = (id) => `(() => { const s = document.getElementById("rsp-pregunta"); s.value = ${JSON.stringify(id)}; s.dispatchEvent(new Event("change")); })()`;
  const clicPlataforma = (id) => `document.querySelector('.rsp-plat[data-plataforma="${id}"]').click()`;
  const clicPerfil = (id) => `document.querySelector('.rsp-perfil[data-perfil="${id}"]').click()`;

  const salida = { errores };
  PARCIAL = salida;
  await ancho(1280);

  /* ── 1 · La entrada en la ficha ─────────────────────────────────────── */
  /* La zona cualitativa llega después de la ficha; con ella, la entrada. */
  const fichaLista = `!!document.querySelector("#vista .ficha .rsp-entrada, #vista .ficha .zona")`;
  await pegar(`${urlArtool}#/marca/${marca}`);
  await esperar(fichaLista, 300);
  salida.entradaArtool = await evaluar(ENTRADA);
  await pegar(`${urlArtool}#/marca/${marca}?vs=${encodeURIComponent(comparada)}`);
  await esperar(fichaLista, 300);
  await dormir(300);
  salida.entradaComparando = await evaluar(ENTRADA);

  /* De la ficha a la página, con el botón. */
  await pegar(`${urlArtool}#/marca/${marca}`);
  await esperar(fichaLista, 300);
  estado.pedidos.length = 0;
  salida.desdeLaFicha = await tras(`document.querySelector("#vista .rsp-entrada button").click()`);
  salida.pedidosDeLaPrimera = [...estado.pedidos];

  /* ── 2 · Corridas: flechas y teclado ─────────────────────────────────── */
  salida.siguiente = await tras(`document.querySelector(".rsp-sig").click()`);
  await dormir(700);
  salida.siguiente = await leer();
  salida.teclaDerecha = await tecla("ArrowRight");
  salida.teclaDerechaOtraVez = await tecla("ArrowRight");
  salida.teclaIzquierda = await tecla("ArrowLeft");
  salida.anterior = await tras(`document.querySelector(".rsp-ant").click()`);
  await dormir(700);
  salida.anterior = await leer();

  /* ── 3 · Pregunta de marca, perfiles, plataforma ────────────────────── */
  estado.pedidos.length = 0;
  salida.marca21 = await tras(elegirPregunta("2.1"));
  salida.financiero = await tras(clicPerfil("financiero"));
  salida.pedidosFinanciero = [...estado.pedidos];
  salida.marca22 = await tras(elegirPregunta("2.2"));
  salida.gemini = await tras(clicPlataforma("gemini"));
  salida.cambioSinGemini = await tras(elegirPregunta("5.1"));
  salida.copilotEnMarca = await tras(clicPlataforma("copilot"));

  /* ── 4 · Estados: cargando, error del servidor ──────────────────────── */
  await evaluar(elegirPregunta("1.3"));
  await dormir(300);
  salida.cargando = await leer();
  await esperar(LISTA);
  salida.errorServidor = await tras(elegirPregunta("1.4"));

  /* ── 5 · La dirección, pegada ───────────────────────────────────────── */
  salida.porDefecto = await pegarRespuestas(urlArtool);
  salida.pegadaPerfil = await pegarRespuestas(urlArtool, "?plataforma=claude&pregunta=2.1&perfil=laboral");
  salida.pegadaCopilot = await pegarRespuestas(urlArtool, "?plataforma=copilot&pregunta=2.2");
  salida.pegadaPerfilSobrante = await pegarRespuestas(urlArtool, "?plataforma=chatgpt&pregunta=2.2&perfil=financiero");
  salida.pegadaPreguntaDesconocida = await pegarRespuestas(urlArtool, "?pregunta=9.9");
  estado.pedidos.length = 0;
  salida.pegadaPlataformaDesconocida = await pegarRespuestas(urlArtool, "?plataforma=zapato&pregunta=1.1");
  salida.pedidosPlataformaDesconocida = [...estado.pedidos];
  salida.pegadaSinPerfil = await pegarRespuestas(urlArtool, "?plataforma=chatgpt&pregunta=2.1");
  /* La pregunta privada: el catálogo se cargó con una cuenta de la organización y la
   * respuesta se pide como si ya no lo fuera; el servidor responde 404. */
  await pegarRespuestas(urlArtool, "?plataforma=chatgpt&pregunta=2.2");
  estado.artool = false;
  salida.prohibida = await tras(elegirPregunta("3.1"));
  estado.artool = true;

  /* Todo pedido de respuesta pasa por `pedir` (el de app.js): así un 403 hace
   * lo mismo que en cualquier otra llamada del panel. Se envuelve `pedir` en
   * la página y se mira por dónde pasa cada pedido. */
  await pegarRespuestas(urlArtool, "?plataforma=chatgpt&pregunta=2.2");
  await evaluar(`(() => { window.__porPedir = []; const o = window.pedir; window.pedir = (u) => { window.__porPedir.push(u); return o(u); }; })()`);
  await tras(elegirPregunta("1.1"));
  salida.porPedir = await evaluar(`window.__porPedir`);
  /* Un 403 en `/respuestas`: en este arnés el panel está en modo local, y ahí
   * `pedir` deja el 403 como error visible (no hay a quién pedirle credencial). */
  estado.cuentaPerdida = true;
  salida.cuentaPerdida = await tras(elegirPregunta("2.2"));
  estado.cuentaPerdida = false;

  /* Atrás desde la página vuelve a la ficha (la selección no apila entradas). */
  await pegar(`${urlArtool}#/marca/${marca}`);
  await esperar(fichaLista, 300);
  await tras(`document.querySelector("#vista .rsp-entrada button").click()`);
  await tras(elegirPregunta("2.2"));
  await tras(clicPlataforma("claude"));
  const h = (await cdp("Page.getNavigationHistory")).result;
  await cdp("Page.navigateToHistoryEntry", { entryId: h.entries[h.currentIndex - 1].id });
  await esperar(fichaLista, 300);
  salida.atras = { hash: await evaluar("location.hash"), ficha: await evaluar(`!!document.querySelector("#vista .ficha")`) };

  /* ── 6 · Capturas y teléfono ────────────────────────────────────────── */
  salida.capturas = {};
  await pegarRespuestas(urlArtool, "?plataforma=chatgpt&pregunta=1.1");
  salida.capturas.escritorio = await captura("respuestas-1280.png");
  await ancho(390);
  salida.telefono = await pegarRespuestas(urlArtool, "?plataforma=chatgpt&pregunta=1.1");
  salida.telefono.desbordes = await evaluar(DESBORDES);
  salida.capturas.telefono = await captura("respuestas-390.png");
  /* Deslizar con el dedo es desplazar la pista: el rótulo la sigue. */
  await evaluar(`(() => { const p = document.querySelector(".rsp-pista"); if (p) p.scrollTo({ left: p.clientWidth, behavior: "auto" }); })()`);
  await dormir(400);
  salida.deslizada = await leer();
  await ancho(1280);

  /* ── 7 · Una cuenta que no es de la organización ─────────────────────────────── */
  estado.artool = false;
  await pegar(`${urlInvitado}#/marca/${marca}`);
  await esperar(fichaLista, 300);
  salida.entradaInvitado = await evaluar(ENTRADA);
  salida.invitado = await pegarRespuestas(urlInvitado);
  salida.invitadoPrivada = await pegarRespuestas(urlInvitado, "?plataforma=chatgpt&pregunta=3.1");

  process.stdout.write(JSON.stringify(salida, null, 1));
  ws.close();
}

async function limpiar() {
  proc.kill("SIGKILL");
  await new Promise((ok) => (proc.exitCode === null ? proc.once("exit", ok) : ok()));
  for (let i = 0; i < 20; i++) {
    try { rmSync(perfil, { recursive: true, force: true }); return; } catch { await dormir(100); }
  }
}

let PARCIAL = null;
let falla = null;
try { await main(); } catch (e) { falla = e; }
await limpiar();
if (falla) {
  console.error(falla?.stack || String(falla));
  console.error("lo mirado hasta la falla:", JSON.stringify(PARCIAL)?.slice(0, 4000));
  process.exit(1);
}
