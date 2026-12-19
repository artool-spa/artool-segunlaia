/* Arnés del logo por tema: carga `app.js` tal cual se sirve y pinta logos con el tema
 * claro y con el oscuro, y repinta al cambiar el tema SIN recargar. Imprime JSON; quien
 * asevera es pytest (`test_logos_dos_versiones.py`). */
import { readFileSync } from "node:fs";
import vm from "node:vm";

class Nodo {
  constructor(tag) {
    this.tag = tag; this.hijos = []; this.attrs = {}; this.className = ""; this.title = "";
    this.style = {}; this.dataset = {}; this.src = undefined; this._texto = "";
  }
  set textContent(v) { this._texto = v == null ? "" : String(v); this.hijos = []; }
  get textContent() { return this._texto; }
  append(...xs) { this.hijos.push(...xs); }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "class") this.className = String(v); }
  replaceWith() {}
  querySelectorAll() { return []; }
  addEventListener() {}
  classList = { add: (c) => { this.className = (this.className + " " + c).trim(); } };
}
const temas = { actual: "claro" };
const imagenes = [];
const oyentes = {};
const documento = {
  addEventListener: (tipo, fn) => { (oyentes[tipo] ||= []).push(fn); },
  createElement: (t) => { const n = new Nodo(t); if (t === "img") imagenes.push(n); return n; },
  documentElement: { getAttribute: (k) => (k === "data-tema" ? temas.actual : null) },
  querySelectorAll: (sel) => (sel === "img.logo" ? imagenes.filter((i) => i.className.split(/\s+/).includes("logo")) : []),
  querySelector: () => new Nodo("div"),
  getElementById: () => new Nodo("div"),
};
const ventana = { addEventListener() {}, temaPanel: { estado: () => temas.actual, elegir() {} } };
const contexto = { document: documento, window: ventana, fetch: async () => ({}), setTimeout: () => {},
  console, Math, Number, String, JSON, encodeURIComponent, URLSearchParams };
vm.createContext(contexto);
vm.runInContext(readFileSync("segunlaia/api/panel/static/citas.js", "utf8"), contexto);
vm.runInContext(readFileSync("segunlaia/api/panel/static/app.js", "utf8"), contexto);
const f = (n) => contexto[n];
const base = { iniciales: "XX", color: "#123456", provisorio: false };
const pintar = (logo) => { const c = f("cuadroMarca")({ ...base, ...logo }, "Equis"); return c.hijos[0]; };
const ver = (img) => ({ clase: img.className, src: img.src, dataSrc: img.dataset.src });

const claroConOscura = { archivo: "x.png", url: null, fondo: "claro",
  oscuro: { archivo: "x.oscuro.png", url: null, fondo: "tema" } };
const blancaSinClara = { archivo: "b.png", url: null, fondo: "oscuro",
  oscuro: { archivo: "b.png", url: null, fondo: "tema" } };
const sinVersionOscura = { archivo: "s.png", url: null, fondo: "claro",
  oscuro: { archivo: "s.png", url: null, fondo: "claro" } };
const delBucket = { archivo: "k.png", url: "/static/logos/k.png?v=7", fondo: "claro",
  oscuro: { archivo: "k.oscuro.png", url: "/static/logos/k.oscuro.png?v=9", fondo: "tema" } };
const servidorViejo = { archivo: "v.png", url: null, fondo: "claro" };

const salida = { claro: {}, oscuro: {}, repintado: {} };
for (const [k, l] of Object.entries({ claroConOscura, blancaSinClara, sinVersionOscura, delBucket, servidorViejo })) {
  temas.actual = "claro"; salida.claro[k] = ver(pintar(l));
  temas.actual = "oscuro"; salida.oscuro[k] = ver(pintar(l));
}
/* El cambio de tema sin recargar: pintado en claro, el tema pasa a oscuro y `repintarLogos` corre. */
temas.actual = "claro";
imagenes.length = 0;
const a = pintar(claroConOscura), b = pintar(sinVersionOscura), c = pintar(delBucket);
const antes = [ver(a), ver(b), ver(c)];
temas.actual = "oscuro"; f("repintarLogos")();
const oscuro = [ver(a), ver(b), ver(c)];
temas.actual = "claro"; f("repintarLogos")();
const vuelta = [ver(a), ver(b), ver(c)];
salida.repintado = { antes, oscuro, vuelta };
/* Un logo del dorso aún sin pedir: solo cambia la dirección anotada. */
temas.actual = "claro"; imagenes.length = 0;
vm.runInContext("DIFERIR_LOGOS = true", contexto);
const d = pintar(claroConOscura);
const dAntes = ver(d);
temas.actual = "oscuro"; f("repintarLogos")();
salida.diferido = { antes: dAntes, despues: ver(d) };
/* El cableado: `montarTema` registra el repintado en el evento `tema-panel`, que el script de
 * `index.html` dispara al cambiar el tema. Se monta, se cambia el tema y se dispara el evento. */
vm.runInContext("DIFERIR_LOGOS = false", contexto);
temas.actual = "claro"; imagenes.length = 0;
f("montarTema")();
const e = pintar(claroConOscura), g = pintar(sinVersionOscura);
const previo = [ver(e).src, ver(g).clase];
temas.actual = "oscuro";
for (const fn of oyentes["tema-panel"] || []) fn();
salida.evento = { oyentes: (oyentes["tema-panel"] || []).length, previo, despues: [ver(e).src, ver(g).clase] };
console.log(JSON.stringify(salida));
