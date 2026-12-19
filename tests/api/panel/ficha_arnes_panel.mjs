/* Mira la FICHA de marca del panel en un navegador de verdad.
 *
 * Lo que sólo un navegador sabe y un test de texto no:
 *
 * 1. **Dónde cae la raya del promedio** en cada uno de los tres relojes (su
 *    ángulo y que cruce el arco), su rótulo, y dónde terminan las puntas del
 *    arco de la marca, contra el valor del payload.
 * 2. **El radar de Visibilidad con su serie de referencia**: la posición de
 *    cada vértice de las dos series y cuál queda detrás.
 * 3. **La marca del promedio en cada barra** de Confiabilidad y
 *    Recomendación: su posición dentro de la pista, contra el payload.
 * 4. Que a 390 px de ancho la página no gane scroll horizontal.
 * 5. Que la Recomendación sin publicar diga «En preparación» y no dibuje
 *    un reloj.
 *
 * Con `--capturas <dir>` guarda además las capturas de pantalla completa
 * (escritorio y teléfono, claro y oscuro).
 *
 *   node ficha_arnes_panel.mjs <url> <chrome> <marca> <url-sin-recomendacion> <url-invitado> [--capturas dir]
 *
 * Chrome headless por CDP, sin paquetes de npm. Imprime JSON por stdout;
 * quien asevera es pytest.
 */
import { mkdtempSync, readFileSync, rmSync, existsSync, mkdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const [url, chrome, marca, urlSin, urlInv] = process.argv.slice(2, 7);
const iCap = process.argv.indexOf("--capturas");
const dirCapturas = iCap > 0 ? process.argv[iCap + 1] : null;

const perfil = perfilTemporal("ficha-panel");
/* Un mouse, también donde no lo hay: el Chrome headless de CI (Linux, sin dispositivo)
 * responde «hover: none», y la franja trata el doble clic y la nota del globo como en un
 * teléfono. `FICHA_PUNTERO=ninguno` lo reproduce. */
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
], { stdio: ["ignore", "ignore", "pipe"] }); // stderr: lo lee esperarPuerto

const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

const puerto = () => esperarPuerto(perfil, proc);

/* Todo lo que se puede medir de la ficha ya pintada. Las coordenadas del
 * reloj van en unidades de su `viewBox`; las de las barras, en píxeles. */
const MEDIDOR = `(() => {
  const f = document.querySelector("#vista .ficha");
  if (!f) return null;
  const num = (n) => Number(n);
  const tarjetas = [...f.querySelectorAll(".indice > .card")].map((c) => {
    const svg = c.querySelector(".medidor svg");
    const raya = svg ? svg.querySelector("line.prom-raya") : null;
    const arco = svg ? svg.querySelector("path.progreso:not(.comparada)") : null;
    const barras = [...c.querySelectorAll(".f-sup")].filter((r) => r.querySelector(".pista")).map((r) => {
      const p = r.querySelector(".pista").getBoundingClientRect();
      const m = r.querySelector("i.prom");
      const mr = m ? m.getBoundingClientRect() : null;
      const e = r.querySelector("i.esc");
      const er = e ? e.getBoundingClientRect() : null;
      /* La ayuda de la fila es su globo: se abre como lo abre el puntero. */
      r.dispatchEvent(new PointerEvent("pointerenter"));
      const g = c.querySelector(".barras-globo");
      const ayuda = g && !g.hidden ? [...g.querySelectorAll(".fg-fila, .fg-tit")].map((x) => x.textContent).join(" · ") : null;
      r.dispatchEvent(new PointerEvent("pointerleave"));
      return {
        nombre: r.querySelector(".nom").textContent,
        valor: r.querySelector(".v").textContent,
        ayuda,
        globoSeCierra: !!g && g.hidden,
        pista: { x: p.left, w: p.width },
        marca: mr ? { centro: mr.left + mr.width / 2, alto: mr.height } : null,
        barra: er ? { x: er.left, w: er.width } : null,
      };
    });
    const ley = c.querySelector(".f-ley-prom");
    const fr = c.querySelector(".franja svg");
    const franja = fr ? {
      ancho: Number(fr.getAttribute("viewBox").split(" ")[2]),
      anillos: [...fr.querySelectorAll("circle.anillo-marca")].map((x) => Number(x.getAttribute("cx"))),
      yo: fr.querySelector("circle.yo") ? Number(fr.querySelector("circle.yo").getAttribute("cx")) : null,
      bandas: fr.querySelectorAll(".banda").length,
      texto: c.querySelector(".franja").textContent,
    } : null;
    return {
      franja,
      titulo: c.querySelector("h3").textContent,
      texto: c.textContent,
      reloj: !!svg,
      centroTexto: c.querySelector(".medidor .centro .n") ? c.querySelector(".medidor .centro .n").textContent : null,
      centroFila: c.querySelector(".medidor .centro .n-fila") ? c.querySelector(".medidor .centro .n-fila").textContent : null,
      diferencia: c.querySelector(".medidor .dif") ? [...c.querySelector(".medidor .dif").children].filter((x) => !x.classList.contains("dif-bola")).map((x) => x.textContent) : null,
      bolaDeLaDiferencia: c.querySelector(".medidor .dif .dif-bola") ? getComputedStyle(c.querySelector(".medidor .dif .dif-bola")).backgroundColor : null,
      colorDelArco: (() => { const a = c.querySelector(".medidor path.progreso:not(.comparada)"); return a ? getComputedStyle(a).stroke : null; })(),
      arco: arco && arco.style.display !== "none" ? (() => {
        const n = (arco.getAttribute("d").match(/-?\\d+\\.?\\d*/g) || []).map(Number);
        return { inicio: [n[0], n[1]], fin: [n[n.length - 2], n[n.length - 1]] };
      })() : null,
      viewBox: svg ? svg.getAttribute("viewBox") : null,
      marca: raya ? {
        dentro: ["x1", "y1"].map((a) => Number(raya.getAttribute(a))),
        fuera: ["x2", "y2"].map((a) => Number(raya.getAttribute(a))),
        trazo: getComputedStyle(raya).stroke,
        rotulo: [...svg.querySelectorAll("text.prom-etq > tspan")].map((t) => t.textContent),
        /* El pin: su punta, el primer punto del triángulo. */
        pin: (() => { const p = svg.querySelector("polygon.prom-pin"); return p ? p.getAttribute("points").split(" ")[0].split(",").map(Number) : null; })(),
      } : null,
      ayudaDelMarcador: raya ? [raya.dataset.tip] : [],
      leyenda: ley ? ley.textContent : null,
      ayudaDeLaLeyenda: ley ? ley.dataset.tip : null,
      cunaDeLaLeyenda: ley && ley.querySelector("line.prom-raya") ? getComputedStyle(ley.querySelector("line.prom-raya")).stroke : null,
      barras,
      ayudaTabla: [...c.querySelectorAll(".f-ayuda .f-ayuda-tabla tbody tr")].map((r) => [...r.children].map((td) => td.textContent)),
      /* El bloque «Menciones juzgadas»: si se ve de verdad (con caja y no
       * oculto por estilo), dónde cae y de qué color son sus cuadritos. */
      conteo: (() => {
        const k = c.querySelector(".conteo");
        if (!k) return null;
        const r = k.getBoundingClientRect();
        return {
          visible: r.width > 0 && r.height > 0 && getComputedStyle(k).visibility !== "hidden" && getComputedStyle(k).display !== "none",
          top: r.top, left: r.left, ancho: r.width, alto: r.height,
          pie: [...k.querySelectorAll("p")].map((p) => p.textContent),
          cuadritos: [...k.querySelectorAll(".cuenta .k")].map((i) => [i.className, getComputedStyle(i).backgroundImage !== "none" ? getComputedStyle(i).backgroundImage : getComputedStyle(i).backgroundColor, i.getBoundingClientRect().width]),
        };
      })(),
      enPreparacion: !!c.querySelector(".en-preparacion"),
      textoEnPreparacion: c.querySelector(".en-preparacion") ? c.querySelector(".en-preparacion").textContent : null,
    };
  });
  const svg = f.querySelector("svg.arana");
  let radar = null;
  if (svg) {
    const puntos = (poly) => (poly.getAttribute("points") || "").trim().split(/\\s+/).map((p) => p.split(",").map(Number));
    const series = [...svg.querySelectorAll("g.arana-serie")].map((g) => ({
      clase: g.getAttribute("class"),
      puntos: puntos(g.querySelector("polygon")),
    }));
    const borde = puntos(svg.querySelector("polygon.arana-borde"));
    const leyenda = [...f.querySelectorAll(".arana-entrada")].map((e) => e.textContent);
    const tabla = [...f.querySelectorAll(".arana-tabla tbody tr")].map((r) => [...r.querySelectorAll("td")].map((t) => t.textContent));
    radar = { series, borde, leyenda, tabla,
      muestras: [...f.querySelectorAll(".arana-leyenda .arana-muestra")].map((m) => m.getAttribute("viewBox")),
      anillos: [...svg.querySelectorAll("text.arana-anillo-v")].map((t) => t.textContent),
      nota: f.querySelector(".escala-ajustada") ? f.querySelector(".escala-ajustada").textContent : null,
      cabecera: [...f.querySelectorAll(".arana-tabla thead th")].map((t) => t.textContent) };
  }
  return {
    tarjetas, radar,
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
    ancho: { pagina: document.documentElement.scrollWidth, ventana: window.innerWidth },
    secciones: [...f.querySelectorAll("h2")].map((h) => h.textContent),
    cejas: [...f.querySelectorAll(".sec-cab .eyebrow")].map((h) => h.textContent),
    textoFicha: f.textContent,
    chips: [...f.querySelectorAll(".cab .f-chip")].map((c) => c.textContent),
    fuentesTexto: f.querySelector(".fuentes-citadas") ? f.querySelector(".fuentes-citadas").textContent : "",
    fuentes: !!f.querySelector(".fuentes-citadas .apilada"),
  };
})()`;

/* Los elementos que se salen del ancho de la ventana sin estar dentro de un
 * contenedor que scrollea por su cuenta: eso es contenido cortado o página
 * con scroll horizontal, aunque `scrollWidth` no lo diga. */
const DESBORDES = `(() => {
  const f = document.querySelector("#vista .ficha");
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
    return r.result.result.value;
  };

  await cdp("Page.enable");
  await cdp("Runtime.enable");

  const abrir = async (destino, bid = marca) => {
    cargada = false;
    await cdp("Page.navigate", { url: destino });
    for (let i = 0; i < 200 && !cargada; i++) await dormir(50);
    for (let i = 0; i < 100; i++) {
      if (await evaluar(`!!document.querySelector("#vista .fila, #vista .cg-fila, #vista .vacio")`)) break;
      await dormir(100);
    }
    await evaluar(`verMarca(${JSON.stringify(bid)})`);
    /* La ficha y las fuentes (que llegan aparte) tienen que estar. */
    for (let i = 0; i < 150; i++) {
      if (await evaluar(`!!document.querySelector("#vista .ficha .fuentes-citadas .apilada, #vista .ficha .fuentes-citadas .f-vacio")`)) break;
      await dormir(100);
    }
    await dormir(200);
    await quieta();
  };
  /* Las series de la ficha se mueven al entrar y al cambiar: se mide cuando
   * terminaron (`<html data-moviendo>` se quita al llegar a su valor final). */
  const quieta = async () => {
    for (let i = 0; i < 100; i++) {
      if (!(await evaluar(`!!document.documentElement.dataset.moviendo`))) return;
      await dormir(50);
    }
  };
  const medir = async () => ({ ...(await evaluar(MEDIDOR)), desbordes: await evaluar(DESBORDES) });
  const ancho = async (w, alto = 900, esquema = "light") => {
    await cdp("Emulation.setDeviceMetricsOverride", { width: w, height: alto, deviceScaleFactor: 1, mobile: w < 600 });
    await cdp("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: esquema }] });
    await dormir(250);
  };
  const captura = async (nombre) => {
    if (!dirCapturas) return;
    mkdirSync(dirCapturas, { recursive: true });
    const alto = await evaluar(`Math.ceil(document.documentElement.scrollHeight)`);
    const w = await evaluar(`window.innerWidth`);
    const r = await cdp("Page.captureScreenshot", { format: "png", captureBeyondViewport: true,
      clip: { x: 0, y: 0, width: w, height: alto, scale: 1 } });
    writeFileSync(join(dirCapturas, nombre.replace(".png", `${process.env.PANEL_CAPTURAS_SUFIJO || ""}.png`)), Buffer.from(r.result.data, "base64"));
  };

  const salida = {};
  await ancho(1280);
  await abrir(`${url}#/marca/${marca}`);
  salida.escritorio = await medir();
  /* La franja de Confiabilidad: rótulo, globo y zoom (rueda con Ctrl,
   * doble clic para volver), con eventos de verdad sobre el SVG. */
  /* Fuentes citadas: el orden de la sección y el filtro por tipo, con clics
   * de verdad en la barra principal y en la leyenda. */
  salida.filtro = await evaluar(`(() => {
    const sec = document.querySelector("#vista .ficha .fuentes-citadas");
    const leer = () => ({
      elegidos: [...sec.querySelectorAll(".apilada:not(.sm) > i.elegido")].map((i) => i.dataset.tipo),
      leyendaElegida: [...sec.querySelectorAll(".leyenda .ley.elegido")].map((l) => l.dataset.tipo),
      filtrando: sec.querySelector(".leyenda").classList.contains("filtrando"),
      sitios: [...sec.querySelectorAll(".doms .dom")].map((d) => ({ d: d.dataset.dom, v: d.querySelector(".v").textContent })),
      plataformas: [...sec.querySelectorAll(".por-sup > .psup")].map((f) => ({ sup: f.dataset.sup, v: f.querySelector(".v").textContent })),
      texto: sec.textContent,
    });
    const out = { titulos: [...sec.querySelectorAll("h3")].map((h) => h.textContent), inicio: leer() };
    const tipos = [...sec.querySelectorAll(".apilada:not(.sm) > i[data-tipo]")].map((i) => i.dataset.tipo);
    out.tipos = tipos;
    const enBarra = (t) => sec.querySelector('.apilada:not(.sm) > i[data-tipo="' + t + '"]');
    const enLeyenda = (t) => sec.querySelector('.leyenda .ley[data-tipo="' + t + '"]');
    enBarra(tipos[1]).click(); out.uno = leer();
    enLeyenda(tipos[2]).click(); out.otro = leer();
    enLeyenda(tipos[2]).click(); out.quitado = leer();
    return out;
  })()`);
  salida.franjaViva = await evaluar(`(async () => {
    const card = [...document.querySelectorAll("#vista .ficha .indice > .card")].find((c) => c.querySelector("h3").textContent === "Confiabilidad");
    const svg = card.querySelector(".franja svg");
    const cuadro = () => new Promise((r) => requestAnimationFrame(() => r()));
    const estado = () => ({
      yo: Number(svg.querySelector("circle.yo").getAttribute("cx")),
      marcas: [...svg.querySelectorAll("g > text")].filter((t) => !t.classList.contains("franja-rot")).map((t) => t.textContent),
    });
    const rot = svg.querySelector("text.franja-rot.rot-yo");
    const raya = svg.querySelector("line.franja-raya");
    const out = { rotulo: rot ? rot.textContent : null, rotuloX: rot ? Number(rot.getAttribute("x")) : null,
      rayaX: raya ? Number(raya.getAttribute("x1")) : null, leyenda: card.querySelector(".franja > p").textContent };
    out.antes = estado();
    /* El globo: el primer círculo con más de dos marcas cerca. */
    const globo = card.querySelector(".franja-globo");
    out.globos = [];
    for (const h of svg.querySelectorAll("circle.hit")) {
      h.dispatchEvent(new PointerEvent("pointerenter"));
      out.globos.push({ visible: !globo.hidden, filas: globo.querySelectorAll(".fg-nom").length, nota: (globo.querySelector(".fg-nota") || {}).textContent || null });
      h.dispatchEvent(new PointerEvent("pointerleave"));
    }
    out.globoOcultoAlSalir = globo.hidden;
    const r = svg.getBoundingClientRect();
    const rueda = (ctrl) => svg.dispatchEvent(new WheelEvent("wheel", { deltaY: -200, ctrlKey: ctrl, clientX: r.left + r.width * 0.8, clientY: r.top + r.height / 2, bubbles: true, cancelable: true }));
    rueda(false); await cuadro();
    out.sinCtrl = estado();
    rueda(true); await cuadro();
    out.acercada = estado();
    const pista = card.querySelector(".franja-pista");
    out.acercadaAncho = Number(svg.getAttribute("viewBox").split(" ")[2]);
    out.pistaAncho = pista ? pista.clientWidth : null;
    out.mapa = card.querySelectorAll(".franja-mapa b").length;
    svg.dispatchEvent(new MouseEvent("dblclick", { bubbles: true }));
    await cuadro();
    out.vuelta = estado();
    /* ‹ · ›: la marca anterior por puntaje y la vuelta a la de la ficha. */
    const pasos = [...card.querySelectorAll(".cg-pasos button")];
    const actual = () => ({ visible: !globo.hidden, actual: (globo.querySelector(".fg-actual .fg-nom") || {}).textContent || null });
    out.pasos = { labels: pasos.map((b) => b.getAttribute("aria-label")) };
    if (pasos.length === 3) {
      pasos[0].click(); await cuadro(); out.pasos.anterior = actual();
      pasos[1].click(); await cuadro(); out.pasos.vuelta = actual();
    }
    return out;
  })()`);
  await captura("ficha-banca-escritorio-claro.png");
  await ancho(1280, 900, "dark");
  await captura("ficha-banca-escritorio-oscuro.png");

  await ancho(390, 844);
  await abrir(`${url}#/marca/${marca}`);
  salida.telefono = await medir();
  await captura("ficha-banca-telefono-claro.png");
  await ancho(390, 844, "dark");
  await captura("ficha-banca-telefono-oscuro.png");

  await ancho(1280);
  await abrir(`${urlSin}#/marca/${marca}`);
  salida.sinRecomendacion = await medir();
  await captura("ficha-banca-escritorio-recomendacion-en-preparacion.png");

  /* ── Una categoría que la grilla no lista se abre igual por enlace ──
   * Se saca «universidades» de la lista de la grilla (como hará el servidor
   * con las categorías no visibles) y se navega por la dirección. */
  await ancho(1280);
  await abrir(`${url}#/marca/${marca}`);
  await evaluar(`(async () => {
    if (!GRILLA) GRILLA = await pedir("/api/grilla");
    GRILLA.categorias = GRILLA.categorias.filter((t) => t.category_id !== "universidades");
    GRILLA_NODO = null;
  })()`);
  salida.enlaces = {};
  for (const [clave, hash] of [["noListada", "#/categoria/universidades"], ["noExiste", "#/categoria/no-existe"]]) {
    await evaluar(`location.hash = ${JSON.stringify(hash)}`);
    await dormir(300);
    for (let i = 0; i < 100; i++) {
      if (!(await evaluar(`!!document.querySelector("#vista .cargando")`))) break;
      await dormir(80);
    }
    await dormir(300);
    salida.enlaces[clave] = await evaluar(`(() => ({
      hash: location.hash, texto: document.querySelector("#vista").textContent,
      titulo: (document.querySelector("#vista h2") || {}).textContent || "",
      filas: document.querySelectorAll("#vista .fila").length,
      migas: document.querySelector("#migas").textContent,
      desglose: !!document.querySelector("#vista .cg-desglose"),
      tituloDesglose: (document.querySelector("#vista .cg-des-titulo") || {}).textContent || "",
      columnas: [...document.querySelectorAll("#vista .cg-rk")].map((c) => ({
        titulo: c.querySelector(".cg-rk-titulo").textContent,
        filas: c.querySelectorAll(".cg-rk-fila").length })),
    }))()`);
  }

  /* ── Una marca de puntajes bajos (radar con escala ajustada) y un grupo puro ── */
  await ancho(1280);
  await abrir(`${url}#/marca/unab`, "unab");
  salida.unab = await medir();
  await captura("ficha-unab-escritorio-claro.png");
  await ancho(1280, 900, "dark");
  await captura("ficha-unab-escritorio-oscuro.png");
  await ancho(390, 844);
  await captura("ficha-unab-telefono-claro.png");
  await ancho(390, 844, "dark");
  await captura("ficha-unab-telefono-oscuro.png");
  await ancho(1280);
  await evaluar(`verMarca("quinenco")`);
  for (let i = 0; i < 100; i++) {
    if (await evaluar(`!document.querySelector("#vista .cargando")`)) break;
    await dormir(80);
  }
  salida.grupoPuro = await evaluar(`document.querySelector("#vista").textContent`);

  /* ── La zona cualitativa, tal como la entrega el servidor ──
   * Se pinta por el camino de verdad (`verMarca` pide `/cualitativa`): como
   * Artool (con la zona privada), como invitado (sin clave `privada`) y en una
   * marca sin extracción (`null`: la zona no se muestra). */
  const esperarCuali = async () => {
    for (let i = 0; i < 100; i++) {
      if (await evaluar(`!!document.querySelector("#vista .ficha .cita-btn")`)) break;
      await dormir(100);
    }
    await dormir(300);
  };
  const leer = async () => ({ ...(await evaluar(`(() => {
    const f = document.querySelector("#vista .ficha");
    return {
      secciones: [...f.querySelectorAll("h2")].map((h) => h.textContent),
      zona: !!f.querySelector(".zona[role=separator]"),
      fichaSobreLaZona: (() => {
        const z = f.querySelector(".zona[role=separator]");
        const h = [...f.querySelectorAll("h2")].find((x) => x.textContent === "Ficha según las IA");
        return !!h && !!z && !!(h.compareDocumentPosition(z) & Node.DOCUMENT_POSITION_FOLLOWING);
      })(),
      citas: f.querySelectorAll(".cita-btn").length,
      /* Las lentes: botones de un grupo segmentado; la elegida, aria-pressed. */
      pestanas: [...f.querySelectorAll(".cq-lentes-seg .cg-seg-op")].map((b) => ({ t: b.textContent, sel: b.getAttribute("aria-pressed"), off: b.disabled })),
      ancho: { pagina: document.documentElement.scrollWidth, ventana: window.innerWidth },
      texto: f.textContent,
    };
  })()`)), desbordes: await evaluar(DESBORDES) });
  await ancho(1280);
  await abrir(`${url}#/marca/${marca}`);
  await esperarCuali();
  salida.cualitativa = { conTodo: await leer() };
  await captura("ficha-banca-cualitativa-artool.png");
  /* Una cita abre la respuesta completa en un modal, con el texto del servidor. */
  await evaluar(`window.__pedidas = []; const _f = window.fetch; window.fetch = (...a) => { window.__pedidas.push(String(a[0])); return _f(...a); };`);
  await evaluar(`document.querySelector("#vista .ficha .cita-btn").click()`);
  for (let i = 0; i < 50; i++) {
    if (await evaluar(`!!document.querySelector("#resp-cuerpo .texto-llm")`)) break;
    await dormir(100);
  }
  salida.cualitativa.modal = await evaluar(`(() => {
    const d = document.getElementById("respuesta-completa");
    return { abierto: d.open, titulo: document.getElementById("resp-tit").textContent,
             cuerpo: document.getElementById("resp-cuerpo").textContent.slice(0, 80),
             meta: document.getElementById("resp-meta").textContent, marcas: d.querySelectorAll("mark.mencion").length,
             pedidas: window.__pedidas.filter((u) => u.includes("/api/respuesta/")) };
  })()`);
  await evaluar(`document.getElementById("resp-cerrar").click()`);
  salida.cualitativa.modalCerrado = await evaluar(`!document.getElementById("respuesta-completa").open`);
  await abrir(`${urlInv}#/marca/${marca}`);
  await esperarCuali();
  salida.cualitativa.invitado = await leer();
  await captura("ficha-banca-cualitativa-invitado.png");
  await abrir(`${url}#/marca/unab`, "unab");
  await dormir(1500);
  salida.cualitativa.sinDatos = await leer();
  await ancho(390, 844);
  await abrir(`${url}#/marca/${marca}`);
  await esperarCuali();
  salida.cualitativa.telefono = await leer();
  await captura("ficha-banca-cualitativa-telefono.png");

  /* ── La franja del rótulo del índice no aparece en ninguna vista ──
   * Se pinta cada vista y se lee TODO el texto de la página, no solo el
   * contenedor que tuvo la franja: si vuelve en otro sitio, aparece acá. */
  const PAGINA = `(() => ({ texto: document.body.textContent, rotulo: !!document.getElementById("rotulo"),
    corrida: (document.getElementById("corrida") || {}).textContent || "" }))()`;
  const esperar = async () => {
    for (let i = 0; i < 100; i++) {
      if (!(await evaluar(`!!document.querySelector("#vista .cargando")`))) break;
      await dormir(80);
    }
    await dormir(250);
  };
  salida.sinRotulo = {};
  await ancho(1280);
  await abrir(`${url}#/marca/${marca}`);
  salida.sinRotulo.ficha = await evaluar(PAGINA);
  await evaluar(`verGrilla(null)`); await esperar();
  salida.sinRotulo.grilla = await evaluar(PAGINA);
  await evaluar(`verCategoria("banca")`); await esperar();
  salida.sinRotulo.categoria = await evaluar(PAGINA);
  await evaluar(`verCelda(${JSON.stringify(marca)}, "chatgpt", null)`); await esperar();
  salida.sinRotulo.celda = await evaluar(PAGINA);
  await captura("ficha-banca-escritorio-sin-rotulo.png");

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
