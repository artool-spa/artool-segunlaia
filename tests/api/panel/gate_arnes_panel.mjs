/* Mira la pantalla del panel de producto: ¿el gate de login TAPA el panel,
 * o no se ve?
 *
 * Lo que hay que probar acá no es el DOM sino la PINTURA. En el panel de
 * avance el atributo `hidden` estaba bien puesto —`app.js` nunca lo sacaba
 * con la auth desactivada— y aun así el overlay cubría la pantalla entera,
 * porque `display:grid` del autor le ganaba al `display:none` que `hidden`
 * hereda de la hoja del navegador, que es de origen UA. Un DOM de juguete,
 * sin cascada CSS, da verde con el bug puesto; por eso acá va un navegador
 * de verdad.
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
// Dos formas de romper /auth/config, las dos para exigir que el front FALLE
// CERRADO —pedir credencial igual, nunca asumir que no hay auth—:
//   "sin-campo"   la respuesta llega pero sin `auth_desactivada` (un
//                 servidor viejo, un despliegue a medio actualizar);
//   "config-rota" la petición ni siquiera llega (red caída, 500), que es la
//                 única rama donde manda el valor por defecto del front.
const modo = process.argv[4] || "normal";

const perfil = perfilTemporal("gate-panel");
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=1280,900", "--remote-debugging-port=0",
  `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  // Nada de red: el único host alcanzable es el servidor del test. Si el
  // front pidiera algo afuera —el script de Google va en el <head>— el test
  // no se cuelga ni depende de internet.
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
  if (modo === "config-rota") {
    await cdp("Page.addScriptToEvaluateOnNewDocument", {
      source: `(() => {
        const original = window.fetch;
        window.fetch = async (u, ...resto) => {
          if (String(u).includes("/auth/config")) throw new TypeError("caída");
          return original(u, ...resto);
        };
      })()`,
    });
  }
  if (modo === "sin-campo") {
    await cdp("Page.addScriptToEvaluateOnNewDocument", {
      source: `(() => {
        const original = window.fetch;
        window.fetch = async (u, ...resto) => {
          const r = await original(u, ...resto);
          if (String(u).includes("/auth/config")) {
            const cuerpo = await r.clone().json();
            delete cuerpo.auth_desactivada;
            return new Response(JSON.stringify(cuerpo),
              { status: r.status, headers: { "content-type": "application/json" } });
          }
          return r;
        };
      })()`,
    });
  }
  await cdp("Page.navigate", { url });
  for (let i = 0; i < 200 && !eventos.includes("Page.loadEventFired"); i++) await dormir(50);

  // `app.js` arranca con un `await fetch("/auth/config")`: el load no basta.
  // Se espera a que la pantalla se haya resuelto a UNO de los dos estados.
  for (let i = 0; i < 100; i++) {
    const listo = await evaluar(`(() => {
      const v = document.getElementById("vista");
      const l = document.getElementById("login");
      return !v.querySelector(".cargando") || !l.hidden;
    })()`);
    if (listo) break;
    await dormir(100);
  }

  const salida = await evaluar(`(() => {
    const vis = (el) => {
      if (!el) return false;
      const cs = getComputedStyle(el);
      const r = el.getBoundingClientRect();
      return cs.display !== "none" && cs.visibility !== "hidden" &&
             r.width > 0 && r.height > 0;
    };
    const login = document.getElementById("login");
    const dentroDelGate = (el) => !!el && (el === login || login.contains(el));
    // Lo que de verdad importa: qué toca el usuario si pincha en el medio
    // de la pantalla. Es inmune a CÓMO se oculte el overlay.
    const centro = document.elementFromPoint(innerWidth / 2, innerHeight / 2);
    const arriba = document.elementFromPoint(innerWidth / 2, 24);

    // La regla tiene que ser GLOBAL, no \`.login[hidden]\`. Se prueba con un
    // elemento que NO es el gate y que trae \`display\` por un id —(1,0,0),
    // la especificidad que una \`[hidden]\` sin \`!important\` pierde—. Si el
    // arreglo se hubiera escrito por caso, esto queda visible.
    const sonda = document.createElement("div");
    sonda.id = "sonda-hidden-global";
    sonda.hidden = true;
    sonda.textContent = "x";
    const css = document.createElement("style");
    css.textContent = "#sonda-hidden-global{display:flex;width:50px;height:50px}";
    document.head.append(css);
    document.body.append(sonda);
    const sondaDisplay = getComputedStyle(sonda).display;
    const sondaSeVe = vis(sonda);
    sonda.remove(); css.remove();

    return {
      gateAtributoHidden: login.hidden,
      gateDisplay: getComputedStyle(login).display,
      gateSeVe: vis(login),
      gateCajaSeVe: vis(document.querySelector(".caja-login")),
      centroEsDelGate: dentroDelGate(centro),
      cabeceraEsDelGate: dentroDelGate(arriba),
      migasSeVen: vis(document.getElementById("migas")),
      contenidoSeVe: vis(document.getElementById("vista")),
      textoDelContenido: document.getElementById("vista").textContent.trim().slice(0, 160),
      sondaDisplay,
      sondaSeVe,
      caja: (() => {
        const c = document.querySelector(".caja-login");
        if (!c) return null;
        const r = c.getBoundingClientRect();
        return { cx: r.left + r.width / 2, cy: r.top + r.height / 2,
                 w: r.width, h: r.height, vw: innerWidth, vh: innerHeight };
      })(),
    };
  })()`);

  process.stdout.write(JSON.stringify(salida, null, 1));
  ws.close();
}

/* La limpieza NO puede voltear el test. Chrome sigue escribiendo su perfil
 * unos milisegundos después del SIGKILL, y un `rmSync` inmediato explota con
 * ENOTEMPTY: el arnés ya había impreso el JSON correcto y el proceso moría
 * igual con código 1, o sea un FALSO ROJO intermitente. Se espera a que el
 * proceso muera, se reintenta un rato, y si el directorio temporal queda ahí
 * se deja: un temp huérfano no es un defecto de la pantalla. */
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
