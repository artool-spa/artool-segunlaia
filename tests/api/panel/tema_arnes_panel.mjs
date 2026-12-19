/* Mira el TEMA del panel (claro u oscuro; sin elección, el del dispositivo) en un Chrome de verdad.
 *
 * Lo que ningún test de texto puede decir: qué colores ganó la cascada con el
 * tema forzado, si la página nace con el tema bueno (sin parpadeo), si la
 * elección sobrevive a recargar, si el cambio del sistema se sigue en vivo y
 * si los logos con papel fijado se leen igual con el tema forzado que con el
 * del sistema. Imprime JSON; quien asevera es pytest.
 *
 *   node tema_arnes_panel.mjs <url> <chrome> [carpeta-de-capturas]
 */
import { mkdtempSync, readFileSync, existsSync, mkdirSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const url = process.argv[2];
const chrome = process.argv[3];
const dirCapturas = process.argv[4] || "";

const perfil = perfilTemporal("tema-panel");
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

  /* Espera una condición OBSERVABLE y, si no llega, falla diciendo cuál. Los
   * `for` de N vueltas que había seguían de largo al agotarse: con el runner
   * lento se medía una pantalla a medias y pytest reportaba un defecto del
   * panel que era de la espera. El plazo es solo la red de seguridad. */
  const esperar = async (que, expr, plazoMs = 120000, cada = 60) => {
    const limite = Date.now() + plazoMs;
    while (Date.now() < limite) {
      if (await evaluar(expr)) return;
      await dormir(cada);
    }
    const vista = await evaluar(`(document.getElementById("vista") || {}).innerHTML?.slice(0, 300)`).catch(() => "?");
    throw new Error(`la pantalla no llegó a «${que}» en ${plazoMs} ms; la vista decía: ${vista}`);
  };
  /* ¿Terminaron las transiciones CSS? Cambiar de tema cruza los colores en
   * ~200 ms; un `dormir(200)` fijo medía a medias en un runner lento (el fondo
   * salía a mitad de camino entre los dos papeles). Se esperan dos cuadros —el
   * cambio de estilo ya se evaluó y la transición ya existe— y se pregunta al
   * navegador si queda alguna corriendo. */
  /* El evento `load` del documento NUEVO (la bandera se baja antes de navegar:
   * `readyState` del documento viejo seguiría diciendo «complete»). */
  const esperarCarga = async () => {
    const limite = Date.now() + 120000;
    while (!cargada && Date.now() < limite) await dormir(50);
    if (!cargada) throw new Error("el documento no terminó de cargar en 120000 ms");
  };
  const VISTA_ARMADA = `(() => { const v = document.getElementById("vista");
    return !!v && v.children.length > 0 && !v.querySelector(".cargando"); })()`;
  const SIN_TRANSICIONES = `new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(() =>
    ok(document.getAnimations().every((a) => !(a instanceof CSSTransition) ||
      a.playState === "finished" || a.playState === "idle")))))`;
  const asentar = async () => {
    const limite = Date.now() + 120000;
    while (Date.now() < limite) {
      if (await evaluar(SIN_TRANSICIONES)) return;
      await dormir(30);
    }
    throw new Error("las transiciones de color no terminaron en 120000 ms");
  };
  const esquema = async (v) => {
    await cdp("Emulation.setEmulatedMedia", { features: [{ name: "prefers-color-scheme", value: v }] });
    await asentar();
  };
  const medidas = (w, alto = 900) => cdp("Emulation.setDeviceMetricsOverride", { width: w, height: alto, deviceScaleFactor: 1, mobile: w < 600 });

  /* Antes de que corra NADA de la página: anota cada valor que toma
   * `data-tema` y si, en ese instante, la hoja de estilos ya estaba en el
   * documento. Un parpadeo es un valor equivocado antes del final, o el tema
   * puesto después de que la hoja pueda pintar. */
  const RASTREO = `(() => {
    window.__tema = [];
    const guardar = () => window.__tema.push({
      tema: document.documentElement.getAttribute("data-tema"),
      hoja: !!document.querySelector('link[rel="stylesheet"]'),
      estado: document.readyState,
    });
    new MutationObserver(guardar).observe(document, { attributes: true, attributeFilter: ["data-tema"], subtree: true });
  })();`;
  const rastro = await cdp("Page.addScriptToEvaluateOnNewDocument", { source: RASTREO });

  const abrir = async (destino = url) => {
    cargada = false;
    await cdp("Page.navigate", { url: destino });
    await esperarCarga();
    /* Antes se esperaba `.caja-logo` e `img.logo[src]`: en la portada (y en
     * lo que quede de la sesión anterior) no existen, la condición NUNCA se
     * cumplía y el `for` agotaba sus 10 s y seguía de largo, dos veces por
     * carga: de ahí los setups de más de 100 s. */
    await esperar("armar la vista", VISTA_ARMADA);
    await esperar("cargar los logos que haya", `[...document.querySelectorAll("#vista img.logo[src]")]
        .every((i) => i.complete && i.naturalWidth > 0)`);
  };
  const recargar = async () => {
    cargada = false;
    await cdp("Page.reload");
    await esperarCarga();
    await esperar("armar la vista", VISTA_ARMADA);
    await asentar();
  };
  const limpiar = async () => { await evaluar(`(() => { try { localStorage.clear(); } catch (e) {} })()`); };

  const LECTURA = `(() => {
    const cs = getComputedStyle(document.documentElement);
    const cuerpo = getComputedStyle(document.body);
    const cab = getComputedStyle(document.querySelector(".cabecera"));
    const px = (v) => parseFloat(v) || 0;
    const ops = [...document.querySelectorAll("#tema [data-tema-op]")].map((b) => ({
      op: b.dataset.temaOp, presionado: b.getAttribute("aria-pressed"),
      nombre: b.getAttribute("aria-label"), titulo: b.title,
      w: b.getBoundingClientRect().width, h: b.getBoundingClientRect().height,
      dentro: b.getBoundingClientRect().right <= window.innerWidth && b.getBoundingClientRect().left >= 0,
      visible: b.getBoundingClientRect().width > 0 && getComputedStyle(b).visibility !== "hidden",
    }));
    /* La píldora que marca el tema que se ve (como en la portada). */
    const caja = document.getElementById("tema"), pil = getComputedStyle(caja, "::before");
    return {
      pildora: { fondo: pil.backgroundColor, mueve: pil.transform, contenido: pil.content },
      tema: document.documentElement.getAttribute("data-tema"),
      elegido: window.temaPanel.estado(),
      guardado: (() => { try { return localStorage.getItem("panel-tema"); } catch (e) { return "ERROR"; } })(),
      colorScheme: cs.colorScheme,
      papel: cs.getPropertyValue("--papel").trim(),
      fondoCuerpo: cuerpo.backgroundColor, tintaCuerpo: cuerpo.color, fondoCabecera: cab.backgroundColor,
      ops,
      desborde: document.documentElement.scrollWidth > window.innerWidth + 1,
      anchoDoc: document.documentElement.scrollWidth, anchoVentana: window.innerWidth,
      cabecera: (() => { const r = document.querySelector(".cabecera").getBoundingClientRect(); return { alto: r.height, ancho: r.width }; })(),
      cajas: (() => {
        const rc = (sel) => { const e = document.querySelector(sel); if (!e) return null; const b = e.getBoundingClientRect();
          return { x: b.x, y: b.y, w: b.width, h: b.height }; };
        return { tema: rc("#tema"), titulo: rc(".marca-app h1"), corrida: rc("#corrida"), migas: rc("#migas"), salir: rc("#salir") };
      })(),
    };
  })()`;

  const TILES = `(() => {
    const px = (v) => parseFloat(v) || 0;
    /* La primera columna de cada desglose en pantalla: cada marca una vez. */
    const sel = "#vista .cg-desglose .cg-rk:first-of-type .caja-logo";
    return [...document.querySelectorAll(sel)].map((c) => {
      const img = c.querySelector("img.logo");
      const mono = c.querySelector(".monograma");
      const el = img || mono;
      const r = el.getBoundingClientRect();
      const cs = getComputedStyle(el);
      return {
        etiqueta: img ? img.getAttribute("alt") : el.textContent,
        src: img ? img.getAttribute("src") : null,
        esImagen: !!img, provisorio: c.classList.contains("provisorio"),
        clases: el.className, fondoCss: cs.backgroundColor, bordeEstilo: cs.borderTopStyle, opacidad: cs.opacity,
        x: r.x + px(cs.borderLeftWidth), y: r.y + px(cs.borderTopWidth),
        w: r.width - px(cs.borderLeftWidth) - px(cs.borderRightWidth),
        h: r.height - px(cs.borderTopWidth) - px(cs.borderBottomWidth),
      };
    });
  })()`;

  const voltear = async (cid) => {
    await evaluar(`verCategoria(${JSON.stringify(cid)})`);
    await esperar("armar el desglose", `!!document.querySelector("#vista .cg-desglose .cg-rk-fila")`);
    /* Cada caja de logo quedó resuelta: su imagen cargada o, si no tiene o no
     * cargó, el monograma (`cuadroMarca` lo pone en el `onerror`). No se exige
     * que haya imágenes: sin los activos de `assets/logos/` todas son
     * monogramas, y el tema se mira igual. Que los logos del fixture estén se
     * comprueba en `TestLosLogosConPapelFijado`, que los busca por nombre. */
    await esperar("cargar los logos del desglose", `(() => {
        const cajas = [...document.querySelectorAll("#vista .cg-desglose .caja-logo")];
        return cajas.length > 0 && cajas.every((c) => {
          const i = c.querySelector("img.logo");
          return i ? i.complete && i.naturalWidth > 0 : !!c.querySelector(".monograma");
        }); })()`);
    await asentar();
  };

  const guardarCaptura = (nombre, data) => {
    if (!dirCapturas) return;
    mkdirSync(dirCapturas, { recursive: true });
    writeFileSync(join(dirCapturas, nombre), Buffer.from(data, "base64"));
  };
  /* Una configuración completa: lectura, tiles pintados y captura. */
  /* Las cinco clases de tile están en dos rubros del fixture: los dos
   * desgloses quedan en pantalla, uno bajo el otro, en una ventana estirada. */
  const mirar = async (nombre) => {
    await voltear("mutuales-seguridad");
    await evaluar(`window.__otroDesglose = document.querySelector("#vista .cg-desglose")`);
    await voltear("chica");
    await evaluar(`document.getElementById("vista").append(window.__otroDesglose)`);
    await dormir(300);
    const anchoVentana = await evaluar(`window.innerWidth`);
    const altoVentana = await evaluar(`window.innerHeight`);
    const altoTotal = await evaluar(`document.documentElement.scrollHeight`);
    await cdp("Emulation.setDeviceMetricsOverride", { width: anchoVentana, height: Math.min(altoTotal, 6000), deviceScaleFactor: 1, mobile: false });
    await evaluar(`window.scrollTo(0, 0)`);
    await dormir(300);
    const lectura = await evaluar(LECTURA);
    const pintadas = await evaluar(TILES);
    const escala = await evaluar(`window.devicePixelRatio`);
    const captura = (await cdp("Page.captureScreenshot", { format: "png" })).result.data;
    await cdp("Emulation.setDeviceMetricsOverride", { width: anchoVentana, height: altoVentana, deviceScaleFactor: 1, mobile: anchoVentana < 600 });
    guardarCaptura(`${nombre}.png`, captura);
    return { lectura, pintadas, escala, captura };
  };
  /* Las series de la ficha se mueven al entrar y al cambiar: se mide cuando
   * terminaron (`<html data-moviendo>` se quita al llegar a su valor final). */
  const quieta = async () => {
    await esperar("que las series dejen de moverse", `!document.documentElement.dataset.moviendo`);
  };
  /* Un cambio de esquema del sistema cruza los colores en una transición de
   * unos 200 ms; un `dormir` fijo la corta a medias en un runner lento. Se
   * espera a que el fondo del cuerpo no cambie en tres lecturas seguidas. */
  const estable = async () => {
    await asentar();
  };
  /* Elegir un tema cruza los colores en un instante corto: se lee al final. */
  const clic = async (op) => {
    await evaluar(`document.querySelector('#tema [data-tema-op="${op}"]').click()`);
    await quieta();
    await asentar();
  };

  /* La cabecera (y, en el teléfono, su menú abierto) para mirarla: solo lo de arriba. */
  const fotoCabecera = async (nombre, alto) => {
    if (!dirCapturas) return;
    await evaluar("window.scrollTo(0, 0)"); await dormir(300);
    const w = await evaluar("window.innerWidth");
    const c = await cdp("Page.captureScreenshot", { format: "png", clip: { x: 0, y: 0, width: w, height: alto, scale: 1 } });
    guardarCaptura(`${nombre}.png`, c.result.data);
  };

  const salida = {};
  await medidas(1280);

  /* 1 · Sistema, con el sistema en claro y en oscuro (sin nada guardado). */
  await esquema("light"); await abrir(); await limpiar(); await abrir();
  salida.sistema_claro = await mirar("tema-sistema-claro");
  await esquema("dark"); await estable();
  salida.sistema_claro_pasa_a_oscuro = await evaluar(LECTURA);   // en vivo, sin recargar
  salida.sistema_oscuro = await mirar("tema-sistema-oscuro");
  await esquema("light"); await estable();
  salida.sistema_oscuro_vuelve_a_claro = await evaluar(LECTURA);

  /* 2 · Forzado oscuro con el sistema en claro; el sistema cambia y NO manda. */
  await clic("oscuro"); await dormir(200);
  salida.forzado_oscuro = await mirar("tema-forzado-oscuro");
  await esquema("dark"); await estable(); await esquema("light"); await estable();
  salida.forzado_oscuro_ante_cambio_del_sistema = await evaluar(LECTURA);
  /* Persiste al recargar, y el rastro de la carga nueva no tiene parpadeo. */
  await recargar();
  salida.forzado_oscuro_recargado = await evaluar(LECTURA);
  salida.rastro_oscuro_recargado = await evaluar(`window.__tema`);

  /* 3 · Forzado claro con el sistema en oscuro. */
  await esquema("dark"); await dormir(200);
  await clic("claro"); await dormir(200);
  salida.forzado_claro = await mirar("tema-forzado-claro");
  await recargar();
  salida.forzado_claro_recargado = await evaluar(LECTURA);
  salida.rastro_claro_recargado = await evaluar(`window.__tema`);

  /* 4 · El «sistema» que guardaba el tercer botón de antes: cuenta como sin elección y sigue al dispositivo. */
  await evaluar(`localStorage.setItem("panel-tema", "sistema")`);
  await recargar();
  salida.heredado = await evaluar(LECTURA);
  await esquema("light"); await estable();
  salida.heredado_sigue = await evaluar(LECTURA);

  /* Capturas de la cabecera a 1366 en claro y en oscuro (elegidos). */
  await medidas(1366);
  await clic("claro"); await dormir(300); await fotoCabecera("cabecera-1366-claro", 110);
  await clic("oscuro"); await dormir(300); await fotoCabecera("cabecera-1366-oscuro", 110);
  await medidas(1280);

  /* 5 · Teléfono: el control cabe, no hay scroll horizontal. */
  await medidas(390, 844);
  await esquema("light"); await abrir();
  /* En producción «Salir» se ve (en local sin sesión está oculto): se mide con él. */
  await evaluar(`document.getElementById("salir").hidden = false`);
  /* En el teléfono el tema vive en el menú de la cabecera: se abre para mirarlo. */
  await evaluar(`(() => { const b = document.querySelector(".sia-menu-btn"); if (b && b.getAttribute("aria-expanded") !== "true") b.click(); })()`);
  await dormir(200);
  await clic("oscuro"); await dormir(200);
  await fotoCabecera("menu-390-oscuro", 420);
  salida.telefono = await mirar("tema-telefono-oscuro");
  await clic("claro"); await dormir(200);
  await fotoCabecera("menu-390-claro", 420);
  salida.telefono_claro = await mirar("tema-telefono-claro");
  await medidas(1280);

  /* 6 · Foco con teclado: el botón enfocado tiene contorno visible. */
  await evaluar(`document.activeElement && document.activeElement.blur()`);
  let foco = null;
  for (let i = 0; i < 40; i++) {
    await cdp("Input.dispatchKeyEvent", { type: "rawKeyDown", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9 });
    await cdp("Input.dispatchKeyEvent", { type: "keyUp", key: "Tab", code: "Tab", windowsVirtualKeyCode: 9 });
    foco = await evaluar(`(() => { const a = document.activeElement; if (!a || !a.dataset || !a.dataset.temaOp) return null;
      const cs = getComputedStyle(a); return { op: a.dataset.temaOp, outlineStyle: cs.outlineStyle, outlineWidth: cs.outlineWidth,
      enfocadoVisible: a.matches(":focus-visible") }; })()`);
    if (foco) break;
  }
  salida.foco = foco;
  /* Enter sobre el botón enfocado lo activa (es un <button>). */
  if (foco) {
    await cdp("Input.dispatchKeyEvent", { type: "keyDown", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, text: "\r" });
    await cdp("Input.dispatchKeyEvent", { type: "keyUp", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13 });
    await dormir(200);
    salida.tras_enter = await evaluar(LECTURA);
  }

  /* 7 · Sin almacenamiento (lanza al leer y al escribir): se comporta como «sistema». */
  await cdp("Page.removeScriptToEvaluateOnNewDocument", { identifier: rastro.result.identifier });
  const romper = await cdp("Page.addScriptToEvaluateOnNewDocument", { source: `(() => {
    const falla = () => { throw new DOMException("bloqueado", "SecurityError"); };
    Object.defineProperty(window, "localStorage", { get: falla, configurable: true });
  })();` });
  await esquema("dark"); await dormir(100);
  await abrir();
  salida.sin_almacenamiento_sistema = await evaluar(LECTURA);
  await clic("claro"); await dormir(200);
  salida.sin_almacenamiento_elegido = await evaluar(LECTURA);
  await cdp("Page.removeScriptToEvaluateOnNewDocument", { identifier: romper.result.identifier });

  await new Promise((ok) => process.stdout.write(JSON.stringify(salida), ok));
}

main().then(() => { proc.kill(); process.exit(0); },
  (e) => { console.error(e); proc.kill(); process.exit(1); });
