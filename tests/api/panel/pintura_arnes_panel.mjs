/* Mira la PINTURA del panel de producto en un navegador de verdad.
 *
 * Tres cosas que ningún test de texto ni de DOM de juguete puede decir:
 *
 * 1. **La caja del logo.** Los 375 activos de `assets/logos/` son todos
 *    512×256, o sea 2:1. Con un tile cuadrado y `object-fit: contain` el
 *    navegador pinta la marca a la mitad de la altura del cuadro y el resto
 *    queda vacío: en pantalla sale una hilacha, o nada cuando el activo
 *    trae margen interno. Un test que lea `styles.css` y afirme que dice
 *    2:1 no prueba nada —la cascada decide, no el texto de la regla— y
 *    jsdom resuelve por especificidad sin respetar el origen de la hoja del
 *    navegador, así que da verde con el defecto puesto. Lo único que lo
 *    prueba es medir `getBoundingClientRect` contra `naturalWidth`/
 *    `naturalHeight` del activo real, en Chrome.
 *
 * 2. **El encabezado de corrida.** Que diga de qué corrida son las cifras y
 *    cuándo se calcularon, con el panel completo servido y arrancado.
 *
 * 3. **La miga de pan del drill-down.** Se llama a `verCelda` con DOS
 *    argumentos a propósito: el tercero es opcional y el camino de vuelta a
 *    la categoría no puede depender de que alguien se acuerde de pasarlo.
 *
 * Chrome headless por CDP, sin un solo paquete de npm: `WebSocket` es
 * global desde Node 22. Imprime JSON por stdout; quien asevera es pytest.
 */
import { mkdtempSync, readFileSync, rmSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const url = process.argv[2];
const chrome = process.argv[3];

const perfil = perfilTemporal("pintura-panel");
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=1280,900", "--remote-debugging-port=0",
  `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  // Nada de red: el único host alcanzable es el servidor del test.
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
  "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] }); // stderr: lo lee esperarPuerto

const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

const puerto = () => esperarPuerto(perfil, proc);

/* El cuadro de un logo, medido. `object-fit: contain` deja la IMAGEN
 * centrada dentro de la caja sin deformarla, así que la caja y lo pintado
 * solo coinciden si la caja tiene la proporción del activo. Lo pintado se
 * calcula igual que lo hace el navegador y se devuelve junto a la caja:
 * así el fallo dice cuántos píxeles se perdieron, no solo que falló. */
const MEDIDOR = `(img) => {
  const r = img.getBoundingClientRect();
  const cs = getComputedStyle(img);
  const px = (v) => parseFloat(v) || 0;
  /* La caja que se mide es la de CONTENIDO, no la de borde: \`object-fit\`
   * encuadra la imagen dentro del contenido, así que es ahí donde la
   * proporción tiene que valer. Medir el borde de afuera daría por buena
   * una caja que todavía deja franjas vacías. */
  const cajaW = r.width - px(cs.borderLeftWidth) - px(cs.borderRightWidth)
              - px(cs.paddingLeft) - px(cs.paddingRight);
  const cajaH = r.height - px(cs.borderTopWidth) - px(cs.borderBottomWidth)
              - px(cs.paddingTop) - px(cs.paddingBottom);
  const natW = img.naturalWidth, natH = img.naturalHeight;
  let pintW = cajaW, pintH = cajaH;
  if (cs.objectFit === "contain" && natW > 0 && natH > 0) {
    const escala = Math.min(cajaW / natW, cajaH / natH);
    pintW = natW * escala; pintH = natH * escala;
  }
  return {
    alt: img.alt, src: img.getAttribute("src"),
    cajaW, cajaH, bordeW: r.width, bordeH: r.height,
    natW, natH, pintW, pintH,
    objectFit: cs.objectFit,
    cargo: img.complete && natW > 0,
  };
}`;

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
  const evaluar = async (expr) => {
    const r = await cdp("Runtime.evaluate", {
      expression: expr, returnByValue: true, awaitPromise: true,
    });
    if (r.result?.exceptionDetails) throw new Error(JSON.stringify(r.result.exceptionDetails));
    return r.result.result.value;
  };

  await cdp("Page.enable");
  await cdp("Runtime.enable");
  await cdp("Page.navigate", { url });
  for (let i = 0; i < 200 && !eventos.includes("Page.loadEventFired"); i++) await dormir(50);

  // La grilla se arma después de `/auth/config`, `/api/categorias` y
  // `/api/grilla`. Lo que la declara pintada es un tile de marca: en la
  // pantalla inicial no hay filas, hay podios.
  for (let i = 0; i < 100; i++) {
    const listo = await evaluar(
      `!!document.querySelector("#vista .caja-logo")`);
    if (listo) break;
    await dormir(100);
  }
  // Y las imágenes tienen que haber cargado: sin `naturalWidth` no hay
  // proporción del activo contra la que medir la caja. Solo cuentan las que
  // ya tienen `src`: las del dorso de las tarjetas esperan a que se dé vuelta.
  for (let i = 0; i < 100; i++) {
    const listas = await evaluar(`(() => {
      const im = [...document.querySelectorAll("#vista img.logo[src]")];
      return im.length > 0 && im.every((i) => i.complete && i.naturalWidth > 0);
    })()`);
    if (listas) break;
    await dormir(100);
  }

  const salida = {};

  /* Dar vuelta una tarjeta: es la única manera de tener FILAS de marca en
   * pantalla. La grilla muestra podios, y el tile de un podio es más grande
   * —el del líder— o más chico —los de abajo— que el de una fila a
   * propósito: el tamaño es la jerarquía del podio. Mezclarlos en una misma
   * medida diría que el tile «cambia de tamaño» cuando lo que cambia es de
   * sitio. */
  /* El desglose de un rubro: sus marcas en filas, con su logo. Se mira la
   * primera columna de rankings (cada marca una vez). */
  const DORSO = "#vista .cg-desglose .cg-rk:first-of-type";
  const voltear = async (cid) => {
    await evaluar(`verCategoria(${JSON.stringify(cid)})`);
    for (let i = 0; i < 100; i++) {
      const ok = await evaluar(
        `!!document.querySelector("${DORSO} .cg-rk-fila")`);
      if (ok) break;
      await dormir(60);
    }
    // Y que las imágenes de ESTE dorso hayan cargado: sin `naturalWidth`
    // no hay proporción del activo contra la que medir la caja.
    for (let i = 0; i < 100; i++) {
      const listas = await evaluar(`(() => {
        const im = [...document.querySelectorAll(
          "${DORSO} img.logo")];
        return im.length > 0 && im.every((i) => i.complete && i.naturalWidth > 0);
      })()`);
      if (listas) break;
      await dormir(60);
    }
    /* Y que la VUELTA haya terminado. La tarjeta rota medio segundo, y
     * durante la rotación `getBoundingClientRect` devuelve la proyección
     * del tile girado: medir ahí daría una caja aplastada y una captura
     * que lee los píxeles de al lado. El margen es sobre la duración
     * declarada en `styles.css`. */
    await dormir(700);
  };

  /* Los tiles de una FILA, leídos del dorso que está dado vuelta. */
  /* `replaceAll`: el lector nombra el selector TRES veces —las cajas, las
   * filas y la grilla de la primera fila—. Con un `replace` a secas queda
   * `__SEL__ .fila` sin sustituir, `columnaDeLaFila` sale `null` y las
   * cajas vienen de toda la pantalla en vez de la tarjeta que se pidió. */
  const TILES = (sel) => LECTOR_DE_TILES.replaceAll("__SEL__", sel);
  const LECTOR_DE_TILES = `(() => {
    const medir = ${MEDIDOR};
    const vis = (el) => {
      if (!el) return false;
      const cs = getComputedStyle(el);
      const r = el.getBoundingClientRect();
      return cs.display !== "none" && cs.visibility !== "hidden" &&
             r.width > 0 && r.height > 0;
    };
    const cajas = [...document.querySelectorAll("__SEL__ .caja-logo")].map((c) => {
      const img = c.querySelector("img.logo");
      const mono = c.querySelector(".monograma");
      const r = c.getBoundingClientRect();
      const esquina = getComputedStyle(c, "::after");
      const interior = img || mono;
      const ci = interior ? getComputedStyle(interior) : null;
      return {
        provisorio: c.classList.contains("provisorio"),
        title: c.title || "",
        cajaW: r.width, cajaH: r.height,
        img: img ? medir(img) : null,
        mono: mono ? (() => {
          const rm = mono.getBoundingClientRect();
          return {
            texto: mono.textContent,
            w: rm.width, h: rm.height,
            fontPx: parseFloat(getComputedStyle(mono).fontSize),
            // ¿Las iniciales CABEN? Si el texto desborda la caja, el
            // monograma dejó de ser legible aunque el nodo exista.
            desborda: mono.scrollWidth > mono.clientWidth + 1 ||
                      mono.scrollHeight > mono.clientHeight + 1,
            seVe: vis(mono),
          };
        })() : null,
        // Las dos señales del tratamiento \`provisorio\`, medidas y no leídas
        // del archivo: el borde discontinuo y la esquina doblada.
        bordeEstilo: ci ? ci.borderTopStyle : null,
        esquinaContent: esquina.content,
        esquinaBorde: esquina.borderBottomWidth,
      };
    });
    return {
      cajas,
      filas: document.querySelectorAll("__SEL__ .cg-rk-fila").length,
      // La columna del logo en la fila: si la caja creció y la columna no,
      // el logo se desborda sobre el nombre.
      columnaDeLaFila: (() => {
        const f = document.querySelector("__SEL__ .cg-rk-fila .cg-rk-logo");
        return f ? \`\${f.getBoundingClientRect().width}px\` : null;
      })(),
    };
  })()`;

  /* Las cinco clases de tile no caben en una sola categoría del fixture, y
   * lo que se mide es la caja, que es la misma en las dos. Se recorren los
   * dos dorsos y se juntan: medir solo uno dejaría tres clases sin mirar. */
  salida.tiles = { cajas: [], columnaDeLaFila: null };
  for (const cid of ["mutuales-seguridad", "chica"]) {
    await voltear(cid);
    /* `.dorso` y no la tarjeta entera: la CARA sigue en el DOM, rotada
     * para atrás, con sus tres tiles de podio. Sin acotar, las cajas del
     * podio —más grandes y más chicas a propósito— se mezclarían con las
     * de las filas y la medida diría que el tile cambia de tamaño. */
    const parcial = await evaluar(TILES(DORSO));
    salida.tiles.cajas.push(...parcial.cajas);
    salida.tiles.columnaDeLaFila =
      salida.tiles.columnaDeLaFila || parcial.columnaDeLaFila;
  }

  /* El podio de la grilla ya no existe: la pantalla inicial es la lista de rubros. */

  /* ── La PINTURA del tile: una captura de pantalla de verdad ──────────
   *
   * Lo anterior mide la caja; esto mide lo que quedó pintado adentro. Son
   * preguntas distintas: un logotipo blanco sobre un tile claro tiene la
   * caja perfecta y no se ve. Y leer el CSS tampoco sirve —`background` en
   * la hoja no dice qué ganó la cascada ni qué tono tiene el activo—, así
   * que acá se devuelven los rectángulos y una captura, y quien mide los
   * píxeles es pytest.
   *
   * Se mira con UNA tarjeta dada vuelta: así en la misma pantalla conviven
   * las filas de esa categoría y los podios de las otras, que es donde
   * están las cinco clases de tile. El rectángulo es el de CONTENIDO, sin
   * el borde: el borde del tile es de otro color y, contado como fondo,
   * ensuciaría la medida.
   */
  /* Las cinco clases de tile están repartidas en dos rubros del fixture: se
   * dejan los dos desgloses en pantalla, uno debajo del otro, y la ventana
   * se estira para que la captura los vea enteros. */
  await voltear("mutuales-seguridad");
  await evaluar(`window.__otroDesglose = document.querySelector("#vista .cg-desglose")`);
  await voltear("chica");
  await evaluar(`document.getElementById("vista").append(window.__otroDesglose)`);
  await dormir(300);
  const altoTotal = await evaluar(`document.documentElement.scrollHeight`);
  await cdp("Emulation.setDeviceMetricsOverride", { width: 1400, height: Math.min(altoTotal, 6000), deviceScaleFactor: 1, mobile: false });
  await evaluar(`window.scrollTo(0, 0)`);
  await dormir(300);
  salida.pintadas = await evaluar(`(() => {
    const px = (v) => parseFloat(v) || 0;
    /* Solo los tiles que se VEN. Las dos caras de cada tarjeta están en el
     * DOM y una está de espaldas: medir los píxeles donde cae un tile
     * rotado 180° leería lo que hay pintado delante de él, que es otro
     * tile. Lo visible es el dorso de la que está dada vuelta y la cara de
     * todas las demás. */
    const sel = "${DORSO} .caja-logo";
    return [...document.querySelectorAll(sel)].map((c) => {
      const img = c.querySelector("img.logo");
      const mono = c.querySelector(".monograma");
      const el = img || mono;
      const r = el.getBoundingClientRect();
      const cs = getComputedStyle(el);
      return {
        etiqueta: img ? img.getAttribute("alt") : el.textContent,
        src: img ? img.getAttribute("src") : null,
        esImagen: !!img,
        provisorio: c.classList.contains("provisorio"),
        clases: el.className,
        fondoCss: cs.backgroundColor,
        bordeEstilo: cs.borderTopStyle,
        opacidad: cs.opacity,
        x: r.x + px(cs.borderLeftWidth),
        y: r.y + px(cs.borderTopWidth),
        w: r.width - px(cs.borderLeftWidth) - px(cs.borderRightWidth),
        h: r.height - px(cs.borderTopWidth) - px(cs.borderBottomWidth),
      };
    });
  })()`);
  salida.escala = await evaluar(`window.devicePixelRatio`);
  salida.captura = (await cdp("Page.captureScreenshot", { format: "png" })).result.data;
  await cdp("Emulation.clearDeviceMetricsOverride");
  await evaluar(`verGrilla(null)`);

  /* ── El encabezado de corrida ────────────────────────────────────────── */
  salida.corrida = await evaluar(`(() => {
    const c = document.getElementById("corrida");
    const r = c.getBoundingClientRect();
    return {
      texto: c.textContent.trim(),
      hidden: c.hidden,
      display: getComputedStyle(c).display,
      seVe: getComputedStyle(c).display !== "none" && r.width > 0 && r.height > 0,
    };
  })()`);

  /* ── La miga de pan del drill-down ───────────────────────────────────── */
  // DOS argumentos a propósito: `verCelda` recibe la marca como tercero y
  // es opcional. El camino de vuelta a la categoría no puede depender de
  // que quien llama se acuerde de pasarlo.
  await evaluar(`verCelda("mutual", "gemini")`);
  for (let i = 0; i < 100; i++) {
    const listo = await evaluar(`!document.querySelector("#vista .cargando")`);
    if (listo) break;
    await dormir(100);
  }
  salida.celda = await evaluar(`(() => {
    const migas = [...document.getElementById("migas").children]
      .filter((n) => !n.classList.contains("sep"))
      .map((n) => ({ texto: n.textContent.trim(), esBoton: n.tagName === "BUTTON" }));
    return { migas, encabezado: document.querySelector("#vista h2")?.textContent || "" };
  })()`);

  // Y que el paso de la categoría LLEVE a la categoría: una miga que no
  // navega es un adorno con forma de camino.
  salida.celdaVuelta = await evaluar(`(async () => {
    const b = [...document.getElementById("migas").children]
      .find((n) => n.tagName === "BUTTON" &&
                   n.textContent.trim() === "Mutuales de seguridad");
    if (!b) return { pudo: false, encabezado: null };
    b.click();
    for (let i = 0; i < 100; i++) {
      if (!document.querySelector("#vista .cargando")) break;
      await new Promise((r) => setTimeout(r, 50));
    }
    /* El desglose de un rubro se titula «Rubro • nombre»: lo que se compara es el nombre. */
    const des = document.querySelector("#vista .cg-desglose");
    return { pudo: true, encabezado: des ? des.dataset.nombre : (document.querySelector("#vista h2")?.textContent || "") };
  })()`);

  /* ── Las etiquetas de las CINCO vistas ───────────────────────────────
   *
   * El vocabulario del panel vive repartido, así que mirarlo en una
   * pantalla sola no dice nada: la plataforma se nombra en la ficha de
   * marca y otra vez en el drill-down, y la categoría en el ranking, en su
   * ficha y en dos migas distintas. Acá se recorren las cinco y se trae lo
   * que el lector LEE —no el payload—, para que pytest pueda preguntar si
   * quedó algún identificador de la tabla puesto donde va un nombre.
   *
   * Se excluye `.texto-llm` a propósito: ahí adentro está la respuesta del
   * modelo, que puede decir cualquier cosa y no es una etiqueta del panel.
   */
  const ETIQUETAS = `(() => {
    const sel = ".sup-nombre, .donde, h2, .sub, .chip, option, .id, " +
                ".celdas-drill button, .cat-nombre, .cat-tamano, .podio-nombre, " +
                ".arana-nombre, .f-sup .nom, .cg-nombre, .cg-rk-nombre, .cg-des-titulo";
    const v = document.getElementById("vista");
    /* Las dos caras de cada tarjeta están en el DOM y una está de espaldas.
     * Lo que se LEE es la cara de las tarjetas sin voltear y el dorso de la
     * que sí lo está: recoger las dos traería 55 encabezados que nadie ve y
     * el test de identificadores crudos se volvería ruido. */
    const ocultas = [...v.querySelectorAll(
      ".tarjeta-cat.volteada .frente, .tarjeta-cat:not(.volteada) .dorso")];
    const seVe = (n) => !ocultas.some((o) => o.contains(n));
    return {
      vista: [...v.querySelectorAll(sel)].filter(seVe).filter((n) => !n.closest(".cg-portada"))
        .map((n) => (n.matches(".cg-des-titulo") ? n.closest(".cg-desglose").dataset.nombre : n.textContent.trim())),
      migas: [...document.getElementById("migas").children]
        .map((n) => n.textContent.trim()),
    };
  })()`;

  salida.etiquetas = {};
  const verEtiquetas = async (nombre, expr) => {
    await evaluar(expr);
    for (let i = 0; i < 100; i++) {
      if (!(await evaluar(`!!document.querySelector("#vista .cargando")`))) break;
      await dormir(80);
    }
    salida.etiquetas[nombre] = await evaluar(ETIQUETAS);
  };
  await verEtiquetas("grilla", `verGrilla(null)`);
  await verEtiquetas("categoria", `verCategoria("mutuales-seguridad")`);
  await verEtiquetas("marca", `verMarca("mutual")`);
  await verEtiquetas("celda", `verCelda("mutual", "gemini")`);

  process.stdout.write(JSON.stringify(salida, null, 1));
  ws.close();
}

/* La limpieza NO puede voltear el test: Chrome sigue escribiendo su perfil
 * unos milisegundos después del SIGKILL y un `rmSync` inmediato explota con
 * ENOTEMPTY — un falso rojo intermitente con el JSON ya impreso. */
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
