/* Ejecuta `static/citas.js` TAL CUAL se sirve y le pasa los textos que llegan
 * por stdin (JSON: lista de cadenas). Devuelve por stdout, por cada texto, sus
 * tramos (`tramosDeCita`) y lo que `nodosDeCita` pone en el DOM, serializado
 * con un DOM mínimo que solo sabe de `textContent` (no interpreta HTML).
 *
 *   node citas_formato_arnes.mjs <ruta-de-citas.js> < casos.json
 */
import { readFileSync } from "node:fs";
import vm from "node:vm";

class Nodo {
  constructor(tag) { this.tag = tag; this.hijos = []; this._texto = ""; }
  set textContent(v) { this._texto = String(v); this.hijos = []; }
  set innerHTML(_v) { throw new Error("innerHTML prohibido en las citas"); }
  append(...xs) { this.hijos.push(...xs); }
  serial() {
    return `<${this.tag}>` + this._texto.replace(/&/g, "&amp;").replace(/</g, "&lt;")
      + this.hijos.map((h) => (typeof h === "string" ? h : h.serial())).join("") + `</${this.tag}>`;
  }
}
const contexto = { document: { createElement: (t) => new Nodo(t) } };
vm.createContext(contexto);
vm.runInContext(readFileSync(process.argv[2], "utf8"), contexto);
const casos = JSON.parse(readFileSync(0, "utf8"));
const salida = casos.map((t) => ({
  tramos: contexto.tramosDeCita(t),
  texto: contexto.textoDeCita(t),
  nodos: contexto.nodosDeCita(t).map((n) => (typeof n === "string" ? { texto: n } : { html: n.serial() })),
}));
process.stdout.write(JSON.stringify(salida));
