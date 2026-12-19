/* La bandera `con_respuestas` del front, sin navegador: carga `app.js` y
 * `respuestas.js` tal cual se sirven sobre un DOM mínimo, fija la bandera
 * y pinta los bloques que la usan.
 *
 *   node con_respuestas_arnes.mjs <con_respuestas: true|false|ausente>
 *
 * Imprime JSON por stdout; quien asevera es `test_con_respuestas_front.py`. */
import { readFileSync } from "node:fs";
import vm from "node:vm";

class Nodo {
  constructor(tag) {
    this.tagName = String(tag).toUpperCase(); this.children = []; this.className = ""; this._t = "";
    this.style = {}; this.dataset = {}; this.attrs = {}; this.hidden = false; this.isConnected = false;
    const cls = new Set();
    this.classList = {
      add: (c) => cls.add(c), remove: (c) => cls.delete(c), contains: (c) => cls.has(c),
      toggle: (c, f) => { const on = f === undefined ? !cls.has(c) : f; on ? cls.add(c) : cls.delete(c); return on; },
    };
  }
  append(...xs) { xs.forEach((x) => this.children.push(typeof x === "object" ? x : new Texto(String(x)))); }
  replaceChildren(...xs) { this.children = []; this.append(...xs); }
  setAttribute(k, v) { this.attrs[k] = v; }
  addEventListener() {}
  querySelectorAll() { return []; }
  get textContent() { return this._t + this.children.map((c) => c.textContent).join(" "); }
  set textContent(v) { this._t = String(v); this.children = []; }
  get firstElementChild() { return this.children.find((c) => c instanceof Nodo) || null; }
  get clientHeight() { return 0; }
}
class Texto { constructor(t) { this.t = t; } get textContent() { return this.t; } }
const todos = (n, ac = []) => { if (n instanceof Nodo) { ac.push(n); n.children.forEach((h) => todos(h, ac)); } return ac; };
const textoDe = (n) => n.textContent.replace(/\s+/g, " ");

const arg = process.argv[2];
const contexto = {
  document: { createElement: (t) => new Nodo(t), createElementNS: (_, t) => new Nodo(t), querySelector: () => null, getElementById: () => null, addEventListener() {} },
  window: { addEventListener() {} },
  location: { hash: "" },
  console, Math, Number, String, JSON, Object, Array, Set, Map, Promise, RegExp, Date,
  encodeURIComponent, decodeURIComponent, URLSearchParams, parseFloat, isNaN,
  setTimeout, clearTimeout, requestAnimationFrame: undefined,
};
vm.createContext(contexto);
for (const f of ["citas.js", "app.js", "respuestas.js"]) {
  vm.runInContext(readFileSync(`segunlaia/api/panel/static/${f}`, "utf8"), contexto);
}
/* Lo que `arrancar` hace con la respuesta de `/auth/config`. */
const cfg = arg === "ausente" ? {} : { con_respuestas: arg === "true" };
vm.runInContext(`aplicarConfigDeRespuestas(${JSON.stringify(cfg)})`, contexto);
const ev = (c) => vm.runInContext(c, contexto);
const out = {};

out.rutas = {};
for (const h of ["#/marca/b1/respuestas?plataforma=chatgpt", "#/marca/b1/superficie/chatgpt", "#/marca/b1"]) {
  const r = contexto.hashARuta(h);
  out.rutas[h] = { vista: r.vista, canonico: contexto.rutaAHash(r) };
}

const sup = { plataforma: "chatgpt", nombre: "ChatGPT", respuestas: 4, apariciones: 2, por_reactivo: [] };
const b = contexto.bloqueSuperficie(sup, { brand_id: "b1", categorias_de_la_marca: [] });
out.bloque = { boton: todos(b).some((n) => n.tagName === "BUTTON" && /Ver las 4 respuestas/.test(textoDe(n))),
  cifras: textoDe(b).includes("2 de 4") };

out.entrada_visible = ev("respuestasCompletasVisibles()");

const cita = (t, id) => textoDe(contexto.citaBoton(t, ev(`refDeCita(${JSON.stringify(id ? { response_id: id } : null)})`)));
out.cita_con_ref = cita("hola", "r1");
out.cita_sin_ref = cita("hola", null);
out.ref_de_cita = ev('!!refDeCita({ response_id: "r1", texto: "x" })');

const ficha = (canales) => ({ ficha_segun_ias: { campos: ["telefono"], nombres: {}, matriz: { telefono: { chatgpt: { valor: "123", response_id: "r1" } } },
  consenso: {}, consenso_n: {}, canales, ficha_oficial_verificada: true } });
const sec = (canales) => textoDe(contexto.seccionFicha(ficha(canales)));
out.ficha_bajada = sec({}).slice(0, 400);
out.canal_sin_claves = sec({ chatgpt: { sitio: "x.cl", otros: [] } });
out.canal_con_claves_vacias = sec({ chatgpt: { sitio: "x.cl", telefonos: [], correos: [], otros: [] } });
out.canal_con_datos = sec({ chatgpt: { sitio: "x.cl", telefonos: ["600 1"], correos: ["a@b.cl"], otros: [] } });
out.ficha_boton_dato = todos(contexto.seccionFicha(ficha({}))).some((n) => /celda-btn/.test(n.className));

const cuali = { como_te_describen: { base: { superficies: [{ superficie: "chatgpt", primera_oracion: "Es una marca.", response_id: "r1" }], que_es: [], de_quien_es: [], que_ofrece: [] } } };
out.describe = textoDe(contexto.cajaDescribe(cuali.como_te_describen ? { como_te_describen: cuali.como_te_describen } : {}));
out.describe_boton = todos(contexto.cajaDescribe(cuali)).some((n) => /cita-btn/.test(n.className));
out.canal_con_ref = todos(contexto.seccionFicha(ficha({ chatgpt: { sitio: "x.cl", telefonos: [], correos: [], otros: [], response_id: "r9" } })))
  .some((n) => /cq-ver\b/.test(n.className) && /Ver la respuesta completa/.test(textoDe(n)));
try {
  out.conviene = textoDe(contexto.cajaConviene({ conviene: { lentes: [{ id: "l", nombre: "Mirada", definicion: "d", pregunta: "¿p?", por_superficie: [], a_favor: [], en_contra: [], antes_de_decidir: [] }] } }) || new Nodo("x")).slice(0, 330);
} catch (e) { out.conviene = `error: ${e.message}`; }
process.stdout.write(JSON.stringify(out));
