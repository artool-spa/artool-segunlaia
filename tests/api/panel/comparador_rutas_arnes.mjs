/* Las direcciones del comparador, sin navegador: carga `app.js` tal cual se
 * sirve en un contexto mínimo y pasa cada fragmento por `hashARuta` (la URL
 * → el estado) y de vuelta por `rutaAHash` (el estado → la URL canónica).
 *
 *   node comparador_rutas_arnes.mjs '<json: lista de fragmentos>'
 *
 * Imprime JSON por stdout; quien asevera es pytest. */
import { readFileSync } from "node:fs";
import vm from "node:vm";

const nodoFalso = () => ({ append() {}, setAttribute() {}, classList: { add() {} }, style: {}, dataset: {} });
const contexto = {
  document: { createElement: nodoFalso, createElementNS: nodoFalso, querySelector: () => null, getElementById: () => null },
  window: { addEventListener() {} },
  console, Math, Number, String, JSON, encodeURIComponent, decodeURIComponent, URLSearchParams, Set,
};
vm.createContext(contexto);
vm.runInContext(readFileSync("segunlaia/api/panel/static/citas.js", "utf8"), contexto);
vm.runInContext(readFileSync("segunlaia/api/panel/static/app.js", "utf8"), contexto);
const hashes = JSON.parse(process.argv[2]);
const salida = hashes.map((h) => {
  const r = contexto.hashARuta(h);
  return { hash: h, ruta: r, canonico: r ? contexto.rutaAHash(r) : null };
});
process.stdout.write(JSON.stringify({ casos: salida, tope: vm.runInContext("TOPE_DE_CARTERA", contexto) }));
