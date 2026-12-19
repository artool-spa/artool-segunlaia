/* Ejecuta `rubros.js` tal cual se sirve, con un DOM mínimo, y dibuja el
 * desglose de un rubro donde algunas marcas no fueron nombradas.
 * Entrada: JSON por stdin con el payload de `/api/categorias/orden`.
 * Salida: JSON con el texto de cada fila de cada ranking y el resumen que
 * aparece al elegir una marca. Quien asevera es pytest. */
import { readFileSync } from "node:fs";
import vm from "node:vm";

class Nodo {
  constructor(tag) {
    this.tag = tag; this.hijos = []; this.attrs = {}; this.className = ""; this.dataset = {};
    this.style = { setProperty() {} }; this._texto = ""; this.hidden = false; this.scrollLeft = 0;
    this.scrollWidth = 0; this.clientWidth = 0;
    const self = this;
    this.classList = {
      add: (c) => { if (!self.classList.contains(c)) self.className = (self.className + " " + c).trim(); },
      remove: (c) => { self.className = self.className.split(/\s+/).filter((x) => x !== c).join(" "); },
      toggle: (c, on) => { if (on) self.classList.add(c); else self.classList.remove(c); },
      contains: (c) => self.className.split(/\s+/).includes(c),
    };
  }
  set textContent(v) { this._texto = v == null ? "" : String(v); this.hijos = []; }
  get textContent() { return this._texto + this.hijos.map((h) => (typeof h === "string" ? h : h.textContent)).join(""); }
  append(...xs) { this.hijos.push(...xs); }
  replaceChildren(...xs) { this.hijos = xs; this._texto = ""; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "class") this.className = String(v); }
  removeAttribute(k) { delete this.attrs[k]; }
  addEventListener() {}
  scrollTo() {}
  get firstChild() { return this.hijos[0] || null; }
  todos(pred, acc = []) {
    for (const h of this.hijos) if (typeof h !== "string") { if (pred(h)) acc.push(h); h.todos(pred, acc); }
    return acc;
  }
  querySelector(sel) {
    const c = sel.replace(/^\./, "");
    return this.todos((n) => n.classList.contains(c))[0] || null;
  }
  querySelectorAll(sel) { const c = sel.replace(/^\./, ""); return this.todos((n) => n.classList.contains(c)); }
}

const document = { createElement: (t) => new Nodo(t), createElementNS: (_ns, t) => new Nodo(t) };
const window = { matchMedia: () => ({ matches: false, addEventListener() {} }) };
const ctx = vm.createContext({ document, window, requestAnimationFrame: (f) => f(), console });
vm.runInContext(readFileSync(process.argv[2], "utf8"), ctx);

const datos = JSON.parse(readFileSync(0, "utf8"));
const cid = datos.categorias[0].category_id;
const raiz = window.Rubros.desglose(datos, cid, () => null, () => {}, () => {});
const cl = (n, c) => n.querySelectorAll(c);

const filas = {};
for (const rk of cl(raiz, "cg-rk")) {
  const titulo = cl(rk, "cg-rk-titulo")[0].textContent;
  filas[titulo] = cl(rk, "cg-rk-fila").map((f) => ({
    num: cl(f, "cg-rk-num")[0].textContent,
    numClases: cl(f, "cg-rk-num")[0].className,
    nombre: cl(f, "cg-rk-nombre")[0].textContent,
    val: cl(f, "cg-rk-val")[0].textContent,
    aria: f.attrs["aria-label"],
    clases: f.className,
  }));
}

/* Elegir una marca: el resumen que aparece en el panel flotante. */
const resumenes = {};
for (const bid of process.argv.slice(3)) {
  const chip = cl(raiz, "cg-foco-chip").find((c) => c.textContent === datos.categorias[0].marcas.find((m) => m.brand_id === bid).nombre);
  chip.onclick();
  const resumen = cl(raiz, "cg-foco-resumen")[0] || null;
  resumenes[bid] = resumen ? cl(resumen, "cg-foco-puesto").map((p) => p.textContent) : [];
}
console.log(JSON.stringify({ filas, resumenes }));
