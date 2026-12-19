/* Lanzamiento de Chrome común a todos los arneses de navegador.
 *
 * Una prueba no puede dejar un navegador vivo. Aquí queda cubierto todo lo
 * que depende de node: el arnés termine bien, falle, lo interrumpan
 * (SIGINT, SIGTERM, SIGHUP) o reviente con una excepción, Chrome se mata y su
 * perfil se borra. Lo que node no puede cubrir (que lo maten con SIGKILL,
 * como hace el `timeout` de subprocess) lo cubre `tests/api/navegador.py`
 * matando el grupo de procesos entero.
 *
 * - `perfilTemporal(nombre)` crea el `--user-data-dir` con un prefijo fijo
 *   del repo: `segunlaia-chrome-<sesión>-<nombre>-XXXXXX`. La guardia de
 *   pytest reconoce por ese prefijo (y solo por él) lo que es de las
 *   pruebas; el Chrome de una persona nunca lo lleva.
 * - `lanzarChrome(chrome, args, opciones)` es `spawn` más el registro del
 *   cierre. Se niega a lanzar un Chrome cuyo perfil no sea de `perfilTemporal`.
 *
 * El cierre no mata solo al proceso principal: los zygotes de Chrome siguen
 * lanzando hijos (gpu-process, network service) unos milisegundos después de
 * que el principal muere, y esos hijos, huérfanos, vuelven a crear la carpeta
 * del perfil (vacía) DESPUÉS de que se borró. Por eso `cerrar` mata a todo
 * proceso cuyo argumento `--user-data-dir=` es exactamente ese perfil, repite
 * hasta que no queda ninguno, y recién entonces borra la carpeta y comprueba
 * que no volvió.
 */
import { execFileSync, spawn } from "node:child_process";
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

export const PREFIJO_PERFIL = "segunlaia-chrome-";
// pytest fija SEGUNLAIA_NAV_SESION; a mano (sin pytest) la sesión es «manual».
export const SESION = process.env.SEGUNLAIA_NAV_SESION || "manual";

const vivos = new Set(); // { proc, perfil, terminado }
let instalado = false;
const CIERRE_MS = 5000;

/** Espera sin ceder el turno: `cerrar` corre también en el handler de `exit`. */
function dormirSync(ms) {
  Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, ms);
}

/** PIDs vivos con el argumento `--user-data-dir=<perfil>` exacto (los zombis no cuentan).
 *
 * Se busca como palabra en la línea de comandos unida con espacios, no como elemento de argv:
 * en Linux los procesos hijos de Chrome reescriben su línea de comandos (setproctitle) en UN
 * solo argumento con espacios, y la comparación por argumento no los ve. */
export function pidsConPerfil(perfil) {
  const marca = ` --user-data-dir=${perfil} `;
  const hallados = [];
  if (existsSync("/proc/self/cmdline")) { // Linux: sin tope de ancho, y un zombi tiene cmdline vacía
    for (const d of readdirSync("/proc")) {
      if (!/^\d+$/.test(d)) continue;
      try {
        const cmd = readFileSync(`/proc/${d}/cmdline`, "utf8").replaceAll("\0", " ");
        if (` ${cmd} `.includes(marca)) hallados.push(Number(d));
      } catch { /* terminó entre el listado y la lectura */ }
    }
    return hallados;
  }
  let salida = "";
  try {
    salida = execFileSync("ps", ["-axww", "-o", "pid=,stat=,command="], { encoding: "utf8" });
  } catch { return hallados; }
  for (const linea of salida.split("\n")) {
    const m = linea.trim().match(/^(\d+)\s+(\S+)\s+(.*)$/);
    if (m && !m[2].startsWith("Z") && ` ${m[3]} `.includes(marca)) hallados.push(Number(m[1]));
  }
  return hallados;
}

/** Mata al Chrome de `e` y a todo proceso con su perfil; después borra el perfil. */
function cerrar(e) {
  // Al principal se le mata por PID solo mientras node no lo haya recogido (el PID no se recicla).
  if (!e.terminado) {
    try { process.kill(e.proc.pid, "SIGKILL"); } catch { /* ya terminó */ }
  }
  const limite = Date.now() + CIERRE_MS;
  for (;;) {
    const quedan = pidsConPerfil(e.perfil);
    for (const pid of quedan) {
      try { process.kill(pid, "SIGKILL"); } catch { /* ya terminó */ }
    }
    if (quedan.length === 0) {
      try { rmSync(e.perfil, { recursive: true, force: true }); } catch { /* se reintenta */ }
      if (!existsSync(e.perfil) && pidsConPerfil(e.perfil).length === 0) return;
    }
    if (Date.now() > limite) return; // lo que quede lo mata y lo borra la guardia de pytest
    dormirSync(20);
  }
}

function limpiar() {
  for (const e of vivos) cerrar(e);
  vivos.clear();
}

function instalar() {
  if (instalado) return;
  instalado = true;
  process.on("exit", limpiar);
  for (const [sig, codigo] of [["SIGINT", 130], ["SIGTERM", 143], ["SIGHUP", 129]]) {
    process.on(sig, () => { limpiar(); process.exit(codigo); });
  }
  process.on("uncaughtException", (e) => {
    console.error(e && e.stack || e);
    limpiar();
    process.exit(1);
  });
}

/** Carpeta de perfil de Chrome, con el prefijo del repo. */
export function perfilTemporal(nombre) {
  return mkdtempSync(join(tmpdir(), `${PREFIJO_PERFIL}${SESION}-${nombre}-`));
}

/** `spawn(chrome, args, opciones)` con el cierre garantizado. */
export function lanzarChrome(chrome, args, opciones = {}) {
  const flag = args.find((a) => a.startsWith("--user-data-dir="));
  const perfil = flag ? flag.slice("--user-data-dir=".length) : "";
  if (!perfil.includes(`/${PREFIJO_PERFIL}`)) {
    throw new Error(`el perfil de Chrome debe salir de perfilTemporal(): ${perfil || "(sin --user-data-dir)"}`);
  }
  instalar();
  const proc = spawn(chrome, args, opciones);
  const e = { proc, perfil, terminado: false };
  vivos.add(e);
  // Si el principal termina solo, su PID ya no se toca (podría reciclarse); sus hijos y el
  // perfil se cierran igual al salir.
  proc.once("exit", () => { e.terminado = true; });
  return proc;
}
