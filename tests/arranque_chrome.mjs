/* La espera por el arranque de Chrome, común a todos los arneses de navegador.
 *
 * Chrome publica el puerto de depuración en `<perfil>/DevToolsActivePort`.
 * En un runner de CI de 2 núcleos, con otro Chrome arrancando al lado, el
 * arranque en frío pasa de los 10 s que esperaban los arneses, y el test
 * moría con «Chrome no publicó DevToolsActivePort» sin decir cuánto esperó
 * ni si Chrome seguía vivo.
 *
 * - La espera es de 60 s por defecto y se cambia con `CHROME_ESPERA_MS`.
 * - Se sale en cuanto el archivo está completo (en un equipo sano, ~1 s):
 *   subir el tope no alarga los tests que pasan.
 * - Si Chrome TERMINA antes de publicar el puerto, falla de inmediato con su
 *   código o señal de salida: no tiene sentido esperar a un proceso muerto.
 * - El error dice cuánto se esperó, en qué estado quedó el proceso y la cola
 *   de lo que Chrome escribió por stderr (los arneses lo abren con `pipe`).
 */
import { readFileSync, existsSync } from "node:fs";
import { join } from "node:path";

export const ESPERA_MS = Number(process.env.CHROME_ESPERA_MS) > 0
  ? Number(process.env.CHROME_ESPERA_MS) : 60000;

const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

/** Estado del proceso de Chrome, en una frase. */
export function estadoDe(proc) {
  if (proc.exitCode !== null) return `terminó con código de salida ${proc.exitCode}`;
  if (proc.signalCode !== null) return `terminó por la señal ${proc.signalCode}`;
  if (proc.pid === undefined) return "no llegó a lanzarse (spawn falló)";
  return `seguía vivo (pid ${proc.pid})`;
}

/** Espera el puerto de depuración de `proc`, que usa el perfil `perfil`. */
export async function esperarPuerto(perfil, proc, esperaMs = ESPERA_MS) {
  const f = join(perfil, "DevToolsActivePort");
  const t0 = Date.now();
  let falloSpawn = null;
  let cola = "";
  proc.once("error", (e) => { falloSpawn = e; });
  // Hay que vaciar el pipe siempre: con el buffer lleno Chrome se bloquea.
  proc.stderr?.on("data", (d) => { cola = (cola + d).slice(-1500); });
  for (;;) {
    if (existsSync(f)) {
      const l = readFileSync(f, "utf8").split("\n");
      if (l[0] && l[1]) return l[0].trim();
    }
    const ya = Date.now() - t0;
    const muerto = proc.exitCode !== null || proc.signalCode !== null || falloSpawn;
    if (muerto || ya >= esperaMs) {
      if (muerto) await dormir(100); // deja que llegue el último trozo de stderr
      // Una última mirada: Chrome pudo publicar el puerto y salir justo después.
      if (existsSync(f)) {
        const l = readFileSync(f, "utf8").split("\n");
        if (l[0] && l[1]) return l[0].trim();
      }
      throw new Error(
        `Chrome no publicó DevToolsActivePort tras ${ya} ms ` +
        `(tope ${esperaMs} ms, CHROME_ESPERA_MS): el proceso ` +
        (falloSpawn ? `no pudo lanzarse (${falloSpawn.message})` : estadoDe(proc)) +
        (cola.trim() ? `. stderr de Chrome:\n${cola.trim()}` : ". Chrome no escribió nada por stderr"));
    }
    await dormir(50);
  }
}
