/* ¿Qué ve el invitado al que le sacaron el acceso MIENTRAS tenía sesión?
 *
 * El montaje reproduce el único camino por el que un 403 puede llegar a una
 * petición de datos: la vía SILENCIOSA de `entrar`. Una sesión de Firebase
 * viva entrega un token sin pasar por `laPuertaSeAbre`, así que el panel se
 * cree adentro y el «no» aparece recién en `/api/categorias`.
 *
 * Dos cosas se simulan, y las dos a propósito:
 *
 * 1. **La sesión de Firebase**, con un `window.firebase` de juguete puesto
 *    ANTES de que corra `app.js`. No hay login real que hacer en un headless,
 *    y lo que se quiere montar es justamente el estado «ya hay sesión».
 *    Los `<script>` de gstatic no llegan nunca —el arnés corta el DNS— así
 *    que nada pisa el stub.
 *
 * 2. **`auth_desactivada: false`** en `/auth/config`, parcheando `fetch`,
 *    que es el mismo recurso que ya usa `gate_arnes_panel.mjs`. Hace falta
 *    porque el servidor del test inyecta un `token_verifier` —es la única
 *    forma de que un token de juguete llegue a `require_user`— y eso, por
 *    construcción, hace que `/auth/config` declare el modo local. Sin el
 *    parche el front se saltaría el gate por la razón equivocada y el test
 *    no miraría nada.
 *
 * Chrome headless por CDP, sin un paquete de npm. Imprime JSON por stdout;
 * quien asevera es pytest.
 */
import { mkdtempSync, readFileSync, rmSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";

const url = process.argv[2];
const chrome = process.argv[3];

const perfil = perfilTemporal("puerta-panel");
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

/* La sesión viva: `onAuthStateChanged` dispara con un usuario que entrega
 * token. Es exactamente lo que `credencialDeSesionViva` espera encontrar. */
const SESION_VIVA = `(() => {
  const usuario = {
    email: "invitado@fuera.cl",
    getIdToken: async () => "token-de-sesion-viva",
  };
  const objeto = {
    onAuthStateChanged: (cb) => { setTimeout(() => cb(usuario), 0); return () => {}; },
    signOut: async () => {},
    signInWithPopup: async () => ({ user: usuario }),
  };
  const auth = () => objeto;
  auth.GoogleAuthProvider = function () {};
  window.firebase = { apps: [], initializeApp: () => {}, auth };
})()`;

/* `/auth/config` tal como lo serviría el panel desplegado: con auth. */
const CONFIG_CON_AUTH = `(() => {
  const original = window.fetch;
  window.fetch = async (u, ...resto) => {
    const r = await original(u, ...resto);
    if (String(u).includes("/auth/config")) {
      const cuerpo = await r.clone().json();
      cuerpo.auth_desactivada = false;
      return new Response(JSON.stringify(cuerpo),
        { status: r.status, headers: { "content-type": "application/json" } });
    }
    return r;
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
  const evaluar = async (expr) => {
    const r = await cdp("Runtime.evaluate", {
      expression: expr, returnByValue: true, awaitPromise: true,
    });
    if (r.result?.exceptionDetails) {
      throw new Error(JSON.stringify(r.result.exceptionDetails));
    }
    return r.result.result.value;
  };

  await cdp("Page.enable");
  await cdp("Runtime.enable");
  await cdp("Page.addScriptToEvaluateOnNewDocument", { source: SESION_VIVA });
  await cdp("Page.addScriptToEvaluateOnNewDocument", { source: CONFIG_CON_AUTH });
  await cdp("Page.navigate", { url });
  for (let i = 0; i < 200 && !eventos.includes("Page.loadEventFired"); i++) {
    await dormir(50);
  }

  /* Se espera a que la pantalla se RESUELVA: o el gate a la vista, o el
   * área de contenido con algo que no sea «Cargando…». Las dos salidas son
   * estados finales; cuál de las dos es lo que mira el test. */
  for (let i = 0; i < 200; i++) {
    const listo = await evaluar(`(() => {
      const v = document.getElementById("vista");
      const l = document.getElementById("login");
      return !v.querySelector(".cargando") || !l.hidden;
    })()`);
    if (listo) break;
    await dormir(100);
  }
  // Un respiro: con el arreglo puesto, el gate aparece DESPUÉS del 403, y
  // sin él el texto de error aparece en el mismo tick. Esperar un poco más
  // no puede inventar un gate que no se iba a mostrar.
  await dormir(400);

  const salida = await evaluar(`(() => {
    const vis = (el) => {
      if (!el) return false;
      const cs = getComputedStyle(el);
      const r = el.getBoundingClientRect();
      return cs.display !== "none" && cs.visibility !== "hidden" &&
             r.width > 0 && r.height > 0;
    };
    const login = document.getElementById("login");
    return {
      gateAtributoHidden: login.hidden,
      gateSeVe: vis(login),
      gateMensaje: (document.getElementById("login-msg").textContent || "").trim(),
      hayBotonDeEntrar: !!document.querySelector("#login-btn button"),
      textoDelContenido: document.getElementById("vista").textContent.trim().slice(0, 240),
      tarjetas: document.querySelectorAll(".cg-lista .cg-fila").length,
    };
  })()`);

  process.stdout.write(JSON.stringify(salida, null, 1));
  ws.close();
}

/* La limpieza no puede voltear el test: Chrome sigue escribiendo su perfil
 * unos milisegundos después del SIGKILL y un `rmSync` inmediato explota con
 * ENOTEMPTY — un falso rojo intermitente con el JSON correcto ya impreso. */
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
