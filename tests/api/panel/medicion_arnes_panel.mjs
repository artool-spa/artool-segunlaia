/* Mira en un navegador de verdad las TRES variables de la medición.
 *
 * `RUN_ID`, `MATCHER_VERSION` y `ESCENARIO_PESOS` van fijadas en la
 * configuración de despliegue versionada **y** visibles en pantalla. Fijar
 * impide que un despliegue salga apuntando a una medición distinta de la
 * que alguien cree; mostrar permite DETECTAR que igual pasó —un
 * `--set-env-vars` a mano, un rollback a una revisión vieja, una variable
 * cambiada en la consola—. Lo que se comprueba acá es la segunda mitad.
 *
 * **Por qué Chrome y no el DOM de juguete de `front_arnes.mjs`.** Las dos
 * condiciones del rótulo son de PINTURA, no de payload:
 *
 * 1. *Que se vea sin buscarlo.* Un nodo que existe en el DOM pero quedó con
 *    `display: none`, con alto cero o debajo del pliegue no detecta nada, y
 *    eso lo decide la cascada. jsdom resuelve por especificidad sin respetar
 *    el origen de la hoja del navegador: es el mismo verde falso que dejó
 *    pasar el `[hidden]` que tapaba el panel entero.
 * 2. *Que no compita con el contenido.* El tamaño de letra efectivo sale de
 *    la cascada, no de la regla escrita.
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

const perfil = perfilTemporal("medicion-panel");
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

/* Lo que se le pregunta a cada línea del encabezado.
 *
 * `seVe` es la pregunta entera y no `!hidden`: un nodo puede no estar
 * oculto y haber quedado igualmente invisible —alto cero, `visibility`,
 * `display: none` heredado de un ancestro—. `getBoundingClientRect` ya
 * incluye lo que la cascada decidió. */
const LINEA = `(n) => {
  if (!n) return null;
  const r = n.getBoundingClientRect();
  const cs = getComputedStyle(n);
  return {
    texto: n.textContent.trim(),
    hidden: !!n.hidden,
    display: cs.display,
    fontPx: parseFloat(cs.fontSize),
    arriba: r.top, alto: r.height, ancho: r.width,
    seVe: cs.display !== "none" && cs.visibility !== "hidden" &&
          r.width > 0 && r.height > 0,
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

  // El encabezado se pinta con la respuesta de `/api/categorias`, que es la
  // misma llamada que trae el selector. Lo que declara la pantalla cargada
  // es un tile de marca en la grilla: para entonces el encabezado ya pasó.
  for (let i = 0; i < 150; i++) {
    const listo = await evaluar(`!!document.querySelector("#vista .caja-logo")`);
    if (listo) break;
    await dormir(100);
  }

  const salida = { alturaVentana: await evaluar(`window.innerHeight`) };

  salida.encabezado = await evaluar(`(() => {
    const linea = ${LINEA};
    const m = document.getElementById("medicion");
    return {
      corrida: linea(document.getElementById("corrida")),
      medicion: linea(m),
      /* Cada campo del bloque, con las dos formas del valor: la que se ve y
       * la completa. La completa es la condición dura — truncar sin salida
       * al valor entero convierte el rótulo en un adorno: diría que hay una
       * versión sin dejar comprobar cuál. */
      campos: !m ? [] : [...m.querySelectorAll(".campo")].map((k) => {
        const r = k.querySelector(".rotulo-campo");
        const v = k.querySelector(".valor-campo");
        const cs = v ? getComputedStyle(v) : null;
        return {
          rotulo: r ? r.textContent.trim() : null,
          visible: v ? v.textContent.trim() : null,
          title: v ? v.getAttribute("title") : null,
          aria: v ? v.getAttribute("aria-label") : null,
          dataValor: v && v.dataset ? v.dataset.valor : null,
          abreviado: v ? v.classList.contains("abreviado") : null,
          fontPx: cs ? parseFloat(cs.fontSize) : null,
          fontFamily: cs ? cs.fontFamily : null,
          subrayado: cs ? cs.textDecorationLine : null,
        };
      }),
    };
  })()`);

  /* El encabezado es `position: sticky`: tiene que seguir a la vista. Se
   * comprueba DESPUÉS de bajar la página porque «visible al cargar» y
   * «visible mientras se usa el panel» son dos propiedades distintas, y la
   * que importa para detectar algo es la segunda. */
  // La ventana se achica ANTES de bajar: con el fixture de dos categorías
  // la página entra entera en 900px de alto y `scrollTo` no movería nada.
  // Un test que afirma «sigue viéndose tras bajar» sobre un `scrollY` de 0
  // no prueba nada — es el verde que se consigue no haciendo la pregunta.
  await cdp("Emulation.setDeviceMetricsOverride", {
    width: 1280, height: 260, deviceScaleFactor: 1, mobile: false,
  });
  await dormir(200);
  await evaluar(`window.scrollTo(0, document.body.scrollHeight)`);
  await dormir(300);
  salida.trasBajar = await evaluar(`(() => {
    const linea = ${LINEA};
    return {
      desplazamiento: window.scrollY,
      medicion: linea(document.getElementById("medicion")),
    };
  })()`);

  await cdp("Emulation.clearDeviceMetricsOverride");

  /* Y en una ventana de teléfono: si el bloque se cae del encabezado o se
   * esconde en un `@media`, deja de detectar justo donde más se mira de
   * paso. */
  await cdp("Emulation.setDeviceMetricsOverride", {
    width: 390, height: 844, deviceScaleFactor: 2, mobile: true,
  });
  await dormir(300);
  salida.enTelefono = await evaluar(`(() => {
    const linea = ${LINEA};
    return {
      medicion: linea(document.getElementById("medicion")),
      alturaVentana: window.innerHeight,
    };
  })()`);
  await cdp("Emulation.clearDeviceMetricsOverride");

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
