/* Entra al panel con el login de Firebase, EN UN NAVEGADOR, y cuenta qué
 * pasó. Quien asevera es pytest; acá solo se mira y se imprime JSON.
 *
 * **Por qué un navegador y no un DOM de juguete.** Lo que hay que probar no
 * es que el código llame a `signInWithPopup`: es que la credencial que sale
 * del login llegue al servidor en el `Authorization` de las peticiones de
 * datos. El defecto que se busca —un front que se salta el login— se ve
 * IDÉNTICO en pantalla, porque el 401 del servidor empuja de vuelta al gate.
 * Por eso quien asevera mira el lado del SERVIDOR: qué rutas se pidieron y
 * con qué credencial. Acá se reporta además lo que se ve.
 *
 * **El SDK de Firebase se sustituye por un doble** instalado con
 * `Page.addScriptToEvaluateOnNewDocument`, o sea antes de que corra un solo
 * script de la página. Los `<script src>` de gstatic quedan igual en el
 * `<head>` y no se cargan: el navegador corre con la red cortada
 * (`--host-resolver-rules`), que es lo que hace que este test no dependa de
 * internet ni abra un popup de Google de verdad.
 *
 * Modos (argv[5]):
 *   boton        sin sesión previa: hay que apretar el botón. (default)
 *   sesion-viva  ya hay sesión de Firebase: se entra sin apretar nada.
 *   cuenta-ajena el login devuelve una cuenta de otro dominio.
 *   invitado     igual que `boton`, pero con una cuenta de fuera del dominio
 *                que el SERVIDOR tiene dada de alta con el rol Panel: entra
 *                alguien que la regla de dominio sola habría rechazado.
 *   sin-sdk      el doble NO se instala: el SDK nunca llega.
 *   config-rota  `/auth/config` ni siquiera responde. Es la única rama donde
 *                manda el valor por defecto del front, y tiene que fallar
 *                CERRADO: pedir credencial igual, nunca asumir que no hay auth.
 *   config-parcial `/auth/config` responde, pero su bloque `firebase` llega a
 *                medias (un servidor viejo, una variable de entorno a medio
 *                poner). Es el estado en que una comprobación floja «parece»
 *                funcionar: `initializeApp` con `apiKey` vacío no da un error
 *                legible, da un login que falla con un código críptico.
 */
import { mkdtempSync, readFileSync, rmSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../navegador.mjs";

const url = process.argv[2];
const chrome = process.argv[3];
const contenedor = process.argv[4];          // "view" (avance) | "vista" (producto)
const modo = process.argv[5] || "boton";
/* El ID token que devuelve el doble. Lo elige pytest y viaja por argv
 * justamente para que el valor que el test espera del lado del servidor y el
 * que el navegador manda sean EL MISMO dato, no dos copias que podrían
 * separarse. */
const TOKEN_DEL_DOBLE = process.argv[6];
/* Con qué cuenta entra el navegador. Viaja por argv por la misma razón que
 * el token: pytest configura el SERVIDOR para esa cuenta, y si acá hubiera
 * una segunda copia del correo las dos podrían separarse — el navegador
 * entrando con una identidad y el servidor contestando sobre otra, que es
 * exactamente el fixture que mentía antes de 2026-10-01. */
const CORREO_DEL_DOBLE = process.argv[7] || "miembro-1@ejemplo.org";

const perfil = perfilTemporal("login");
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

/* El doble del SDK compat de Firebase. Imita SOLO lo que el front usa, y
 * `onAuthStateChanged` dispara ASÍNCRONO como el de verdad: el front guarda
 * la función de baja antes de que llegue el callback, y un doble síncrono lo
 * rompería con un error que el SDK real no produce. */
function doble({ correo, sesionViva }) {
  return `(() => {
    const huellas = { initConfig: null, hd: null, signOut: 0, getIdToken: 0 };
    window.__huellas = huellas;
    const usuarioDe = (c) => ({
      email: c,
      getIdToken: async () => { huellas.getIdToken++; return ${JSON.stringify(TOKEN_DEL_DOBLE)}; },
    });
    let usuario = ${sesionViva ? `usuarioDe(${JSON.stringify(correo)})` : "null"};
    function GoogleAuthProvider() { this.params = null; }
    GoogleAuthProvider.prototype.setCustomParameters = function (p) {
      this.params = p; huellas.hd = p && p.hd;
    };
    const api = {
      onAuthStateChanged(cb) { setTimeout(() => cb(usuario), 0); return () => {}; },
      async signInWithPopup() {
        usuario = usuarioDe(${JSON.stringify(correo)});
        return { user: usuario };
      },
      async signOut() { usuario = null; huellas.signOut++; },
    };
    const auth = () => api;
    auth.GoogleAuthProvider = GoogleAuthProvider;
    window.firebase = {
      apps: [],
      initializeApp(c) { huellas.initConfig = c; window.firebase.apps.push({}); return {}; },
      auth,
    };
  })()`;
}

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
  if (modo === "config-parcial") {
    await cdp("Page.addScriptToEvaluateOnNewDocument", {
      source: `(() => {
        const original = window.fetch;
        window.fetch = async (u, ...resto) => {
          const r = await original(u, ...resto);
          if (String(u).includes("/auth/config")) {
            const cuerpo = await r.clone().json();
            cuerpo.firebase = { projectId: cuerpo.firebase.projectId };
            return new Response(JSON.stringify(cuerpo),
              { status: r.status, headers: { "content-type": "application/json" } });
          }
          return r;
        };
      })()`,
    });
  }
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
  if (modo !== "sin-sdk") {
    await cdp("Page.addScriptToEvaluateOnNewDocument", {
      source: doble({
        correo: CORREO_DEL_DOBLE,
        sesionViva: modo === "sesion-viva",
      }),
    });
  }
  await cdp("Page.navigate", { url });
  for (let i = 0; i < 200 && !eventos.includes("Page.loadEventFired"); i++) await dormir(50);

  /* La pantalla se resuelve a uno de tres estados: el gate con su botón, el
   * panel ya cargado (modo `sesion-viva`), o el gate con un mensaje que
   * explica por qué no hay login (sin SDK, sin configuración).
   *
   * **No sirve `#login-btn.hidden` como señal**: en el panel de avance nace
   * con `hidden` puesto en el HTML, así que daría «resuelto» en el primer
   * sondeo y la foto saldría antes de que pasara nada. Pasó.
   *
   * La espera tiene que cubrir los 6 s que el front le da al SDK para
   * aparecer; si no, el caso «sin SDK» se fotografía a mitad de camino. */
  const listo = async () => evaluar(`(() => {
    const l = document.getElementById("login");
    const cont = document.getElementById(${JSON.stringify(contenedor)});
    return !!document.querySelector(".btn-login") ||
           (l.hidden && !cont.querySelector(".loading, .cargando")) ||
           document.getElementById("login-msg").textContent.trim() !== "";
  })()`);
  for (let i = 0; i < 150 && !(await listo()); i++) await dormir(100);

  const habiaBoton = await evaluar(`!!document.querySelector(".btn-login")`);
  if (habiaBoton && modo !== "sesion-viva") {
    await evaluar(`document.querySelector(".btn-login").click()`);
    /* Se espera a que el gate se cierre (login OK) o a que el mensaje cambie
     * (cuenta rechazada). Acotado: si no pasa ninguna de las dos, el test
     * tiene que poder decir "no pasó nada", no colgarse. */
    for (let i = 0; i < 80; i++) {
      const fin = await evaluar(`(() => {
        const l = document.getElementById("login");
        return l.hidden || /no entra/i.test(document.getElementById("login-msg").textContent);
      })()`);
      if (fin) break;
      await dormir(100);
    }
  }
  /* Margen para que las peticiones de datos que dispara el arranque lleguen
   * al servidor: lo que de verdad se asevera se mide allá. */
  await dormir(600);
  /* Con el gate ya cerrado, el contenido llega por una petición propia: en un
   * Chrome en frío (primer arranque en un runner de CI) tarda más que el
   * margen de arriba y la foto salía con el panel aún vacío. Se espera, acotado
   * a 8 s, a que el contenido aparezca; si nunca aparece, la foto sale vacía y
   * el test lo dice igual. */
  for (let i = 0; i < 80; i++) {
    const hayContenido = await evaluar(`(() => {
      const l = document.getElementById("login");
      const cont = document.getElementById(${JSON.stringify(contenedor)});
      return !l.hidden || cont.textContent.trim() !== "";
    })()`);
    if (hayContenido) break;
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
    const cont = document.getElementById(${JSON.stringify(contenedor)});
    return {
      gateSeVe: vis(login),
      gateAtributoHidden: login.hidden,
      botonSeVe: vis(document.querySelector(".btn-login")),
      mensaje: document.getElementById("login-msg").textContent.trim().slice(0, 240),
      textoDelContenido: cont.textContent.trim().slice(0, 160),
      huellas: window.__huellas || null,
    };
  })()`);
  salida.habiaBoton = habiaBoton;

  process.stdout.write(JSON.stringify(salida, null, 1));
  ws.close();
}

/* La limpieza NO puede voltear el test: Chrome sigue escribiendo su perfil
 * unos milisegundos después del SIGKILL y un `rmSync` inmediato explota con
 * ENOTEMPTY, o sea un falso rojo intermitente. */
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
