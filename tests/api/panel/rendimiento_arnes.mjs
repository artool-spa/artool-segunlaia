/* Arnés de rendimiento de la pantalla: EJECUTA `app.js` con un DOM de
 * juguete y un `fetch` controlado, para mirar QUÉ se pide y CUÁNDO.
 *
 * La portada pide las categorías y los rubros (`/api/categorias/orden`) a
 * la vez (no uno detrás de otro), y sigue diciendo lo mismo cuando algo falla.
 *
 * Imprime JSON por stdout; quien asevera es pytest.
 */
import { readFileSync } from "node:fs";
import vm from "node:vm";

class Nodo {
  constructor(tag) {
    this.tag = tag; this.hijos = []; this.attrs = {}; this.className = "";
    this.title = ""; this.style = {}; this.dataset = {}; this.hidden = false;
    this.inert = false; this._texto = ""; this._html = null;
    const self = this;
    this.classList = {
      add: (c) => { self.className = (self.className + " " + c).trim(); },
      toggle: (c, on) => { if (on) self.classList.add(c); },
      contains: (c) => self.className.split(/\s+/).includes(c),
    };
  }
  set textContent(v) { this._texto = v == null ? "" : String(v); this.hijos = []; }
  get textContent() {
    return this._texto + this.hijos.map((h) => (typeof h === "string" ? h : h.textContent)).join("");
  }
  append(...xs) { this.hijos.push(...xs); }
  replaceChildren(...xs) { this.hijos = xs; this._texto = ""; }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "class") this.className = String(v); }
  replaceWith() {}
  addEventListener() {}
  contains() { return false; }
  scrollIntoView() {}
  focus() {} close() {} remove() {} removeAttribute() {} showModal() {}
  /** Todos los descendientes que cumplen `pred`. */
  todos(pred) {
    const out = [];
    const ver = (n) => { if (typeof n === "string") return; if (pred(n)) out.push(n); n.hijos.forEach(ver); };
    ver(this);
    return out;
  }
  porClase(c) { return this.todos((n) => String(n.className).split(/\s+/).includes(c)); }
  /* Solo el selector que el front usa para revelar logos. */
  querySelectorAll(sel) {
    if (sel === "img[data-src]") return this.todos((n) => n.tag === "img" && "src" in n.dataset);
    throw new Error("selector no soportado: " + sel);
  }
  get children() { return this.hijos.filter((h) => typeof h !== "string"); }
  querySelector(sel) {
    if (!sel.startsWith(".")) return null;
    const clases = sel.slice(1).split(".");
    return this.todos((n) => clases.every((c) => String(n.className).split(/\s+/).includes(c)))[0] || null;
  }
}

const memo = {};
const documento = {
  createElement: (t) => new Nodo(t),
  createElementNS: (_n, t) => new Nodo(t),
  querySelector: (sel) => (memo[sel] = memo[sel] || new Nodo("div")),
  getElementById: (id) => (memo["#" + id] = memo["#" + id] || new Nodo("div")),
  /* La grilla de rubros escucha Escape y el clic fuera en el documento. */
  addEventListener() {},
};

const registro = [];           // cada fetch, en orden: { url, t }
let pendientes = {};           // url -> { resolver }
let modo = "manual";           // "manual": las respuestas las suelta el ejercicio
let falla = {};                // url -> status de error

const contexto = {
  document: documento,
  window: { addEventListener() {} },
  location: { hash: "" },
  history: { replaceState() {} },
  setTimeout: () => {},
  console, Math, Number, String, JSON, encodeURIComponent, URLSearchParams, Promise,
  Option: function (t, v) { const n = new Nodo("option"); n.textContent = t; n.attrs.value = v; return n; },
  fetch: (url) => {
    registro.push(url);
    return new Promise((resolver) => {
      const status = falla[url] || 200;
      delete falla[url];   // un fallo vale por UNA petición
      const cuerpo = contexto.__cuerpos[url] || {};
      const dar = () => resolver({ ok: status < 400, status, json: async () => cuerpo });
      if (modo === "manual" && !url.includes("validacion")) (pendientes[url] = pendientes[url] || []).push(dar);
      else dar();
    });
  },
  __cuerpos: {},
};
vm.createContext(contexto);
vm.runInContext(readFileSync("segunlaia/api/panel/static/rubros.js", "utf8"), contexto);
vm.runInContext(readFileSync("segunlaia/api/panel/static/citas.js", "utf8"), contexto);
vm.runInContext(readFileSync("segunlaia/api/panel/static/app.js", "utf8"), contexto);

const entrada = JSON.parse(readFileSync(process.argv[2], "utf8"));
const tick = () => new Promise((r) => setImmediate(r));
const f = (n) => contexto[n];
const salida = {};

/* Las funciones que no son de lo que se mira se apagan. */
for (const n of ["montarOpinar", "montarSalir", "pintarCorrida", "pintarMedicion", "pintarVeredicto"])
  contexto[n] = () => {};

const rubro = entrada.rubro;
const otro = { ...JSON.parse(JSON.stringify(rubro)), category_id: "otra-categoria", nombre: "Otro rubro" };
const cuerpos = {
  "/api/categorias": { corrida: null, medicion: null, categorias: [] },
  "/api/categorias/orden": { categorias: [rubro, otro] },
};

async function portada({ hash, fallan, soltar }) {
  registro.length = 0; pendientes = {}; falla = fallan || {}; modo = "manual";
  contexto.__cuerpos = cuerpos;
  contexto.location.hash = hash;
  memo["#vista"] = new Nodo("div");
  const termino = f("cargarElPanel")();
  await tick(); await tick();
  const antesDeSoltar = [...registro];
  for (const url of soltar) { (pendientes[url] || []).forEach((d) => d()); await tick(); await tick(); }
  /* Lo que quede colgado se suelta, para que la función termine. */
  modo = "libre";
  Object.values(pendientes).flat().forEach((d) => d());
  await termino;
  await tick();
  return { antesDeSoltar, total: [...registro], vista: memo["#vista"].textContent };
}

/* 1 · La portada, con la dirección vacía: las dos peticiones salen sin que
 * ninguna haya respondido. */
salida.paralelo = await portada({ hash: "", soltar: ["/api/categorias", "/api/categorias/orden"] });

/* 2 · Si los rubros pedidos de antemano fallan, la pantalla la vuelve a pedir y se
 * pinta igual (el comportamiento de siempre). */
f("vaciarLaPantalla")();
salida.grillaFalla = await portada({
  hash: "", fallan: { "/api/categorias/orden": 500 }, soltar: ["/api/categorias", "/api/categorias/orden"] });

/* 3 · Si fallan las categorías, el mensaje de siempre. */
f("vaciarLaPantalla")();
salida.categoriasFallan = await portada({
  hash: "", fallan: { "/api/categorias": 500 }, soltar: ["/api/categorias", "/api/categorias/orden"] });

/* 4 · Una ficha de marca no necesita los rubros: no se pide de antemano. */
f("vaciarLaPantalla")();
cuerpos["/api/marca/x"] = {};
salida.fichaSinGrilla = await portada({ hash: "#/marca/x", soltar: ["/api/categorias"] });

console.log(JSON.stringify(salida));
