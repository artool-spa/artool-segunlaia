/* Ejecuta `static/precarga.js` TAL CUAL se sirve, contra un DOM y un reloj de
 * juguete, en una serie de situaciones. Imprime JSON; quien asevera es pytest
 * (`test_precarga.py`).
 *
 *   node precarga_arnes.mjs <ruta-de-precarga.js>
 *
 * El reloj es manual: `avanzar(ms)` corre los temporizadores y cuadros
 * vencidos en orden. `fetch` es un doble: cada pedido queda pendiente hasta
 * que la situación lo resuelve, y se anota con qué argumentos llegó.
 */
import { readFileSync } from "node:fs";
import vm from "node:vm";

const codigo = readFileSync(process.argv[2], "utf8");

function mundo({ login = false, vista = "cargando", sinVista = false, punto = false } = {}) {
  let ahora = 0, sec = 0;
  const cola = [];
  const programar = (f, ms) => { const id = ++sec; cola.push({ id, t: ahora + Math.max(0, ms || 0), f }); return id; };
  const cancelar = (id) => { const k = cola.findIndex((x) => x.id === id); if (k >= 0) cola.splice(k, 1); };
  const avanzar = (ms) => {
    const fin = ahora + ms;
    for (;;) {
      cola.sort((a, b) => a.t - b.t || a.id - b.id);
      if (!cola.length || cola[0].t > fin) break;
      const x = cola.shift();
      ahora = x.t;
      x.f(ahora);
    }
    ahora = fin;
  };

  const observadores = [];
  const eventos = [];
  const oyentes = {};
  const nodo = (tag) => {
    const n = {
      tagName: String(tag).toUpperCase(), id: "", hidden: false, children: [], parentNode: null, attrs: {},
      style: { setProperty() {} }, textContent: "", className: "",
      classList: {
        _s: new Set(),
        add(c) { this._s.add(c); }, remove(c) { this._s.delete(c); }, contains(c) { return this._s.has(c); },
        toggle(c, si) { (si === undefined ? !this._s.has(c) : si) ? this._s.add(c) : this._s.delete(c); },
      },
      setAttribute(k, v) { this.attrs[k] = String(v); }, getAttribute(k) { return this.attrs[k] ?? null; },
      appendChild(h) { h.parentNode = n; n.children.push(h); return h; },
      append(...hs) { hs.forEach((h) => n.appendChild(h)); },
      get firstElementChild() { return n.children[0] || null; },
      get isConnected() { return true; },
      /* Lista de selectores como en el DOM: «Cargando…» o una vista marcada ocupada (`aria-busy`). */
      querySelector(sel) {
        for (const x of String(sel).split(",").map((y) => y.trim())) {
          const h = x === ".cargando" ? n.children.find((c) => c.className === "cargando")
            : x === '[aria-busy="true"]' ? n.children.find((c) => c.attrs["aria-busy"] === "true") : null;
          if (h) return h;
        }
        return null;
      },
      querySelectorAll() { return []; },
      getContext() { return new Proxy({}, { get: () => () => ({ data: [] }) }); },
      getBoundingClientRect() { return { width: 12 }; },
      offsetWidth: 12,
    };
    return n;
  };
  const body = nodo("body");
  const puntoN = nodo("span");
  puntoN.className = "sia-punto";
  const head = nodo("head");
  const vistaN = nodo("main");
  vistaN.id = "vista";
  const loginN = nodo("div");
  loginN.id = "login";
  loginN.hidden = !login;
  const ponerVista = (estado) => {
    vistaN.children = [];
    if (estado === "cargando") { const p = nodo("p"); p.className = "cargando"; vistaN.children.push(p); }
    else if (estado === "contenido") { vistaN.children.push(nodo("div")); }
  };
  ponerVista(vista);
  const porId = () => ({ vista: sinVista ? null : vistaN, login: loginN });

  const pedidos = [];
  const fetchOriginal = (url, init) => {
    let resolver;
    const p = new Promise((r) => { resolver = r; });
    pedidos.push({ url, init, resolver });
    return p;
  };
  const documento = {
    head, body, documentElement: nodo("html"),
    createElement: (t) => nodo(t),
    getElementById: (id) => porId()[id] || null,
    querySelectorAll: (sel) => (punto && sel === ".sia-punto" ? [puntoN] : []),
    addEventListener: (t, f) => { (oyentes[t] ||= []).push(f); },
    dispatchEvent: (e) => { eventos.push({ tipo: e.type, t: ahora }); (oyentes[e.type] || []).forEach((f) => f(e)); return true; },
  };
  const ventana = {
    fetch: fetchOriginal,
    devicePixelRatio: 1,
    matchMedia: () => ({ matches: false }),
    addEventListener() {},
  };
  const ctx = {
    window: ventana, document: documento,
    setTimeout: programar, clearTimeout: cancelar,
    /* Como en Chrome, el cuadro trae la hora en que EMPEZÓ, que puede ser anterior a quien lo pidió. */
    requestAnimationFrame: (f) => programar((t) => f(t - 20), 16), cancelAnimationFrame: cancelar,
    performance: { now: () => ahora },
    MutationObserver: class { constructor(f) { this.f = f; observadores.push(this); } observe() {} disconnect() {} },
    Event: class { constructor(t) { this.type = t; } },
    matchMedia: () => ({ matches: false }),
    WeakSet, Promise, Math, Number, String, encodeURIComponent, Proxy,
    Image: class { set src(_) {} },
  };
  ctx.window.window = ctx.window;
  vm.createContext(ctx);
  vm.runInContext(codigo, ctx);

  const mutar = () => observadores.forEach((o) => o.f([]));
  const plano = async () => { for (let i = 0; i < 5; i++) await Promise.resolve(); };
  const precarga = () => body.children.find((h) => h.id === "precarga") || null;
  return {
    avanzar, mutar, plano, pedidos, eventos,
    fetch: (...a) => ventana.fetch(...a),
    ponerVista: (e) => { ponerVista(e); mutar(); },
    marcarOcupada: (si) => { const h = vistaN.children[0]; if (si) h.attrs["aria-busy"] = "true"; else delete h.attrs["aria-busy"]; mutar(); },
    raiz: () => precarga(),
    verLogin: (si) => { loginN.hidden = !si; mutar(); },
    visible: () => { const p = precarga(); return !!(p && p.classList.contains("on")); },
    montada: () => !!precarga(),
    api: () => ventana.precarga,
    fuera: () => eventos.filter((e) => e.tipo === "precarga-fuera").length,
  };
}

const s = {};

/* El punto del logo: se anima sin romperse aunque el primer cuadro llegue
 * con una hora anterior a la de su creación. */
{
  const w = mundo({ vista: "contenido", punto: true });
  let error = null;
  try { w.avanzar(12000); } catch (e) { error = String(e && e.message); }
  s.punto = { error };
}

/* Arranque con la vista en «Cargando…»: aparece al tiro, se queda mientras el
 * pedido sigue pendiente (aunque pasen los 2,5 s del arranque) y se retira
 * cuando la vista tiene contenido; avisa una sola vez. */
{
  const w = mundo();
  w.avanzar(20);
  const alArrancar = w.visible();
  const p = w.fetch("/api/categorias/orden", { headers: { Authorization: "Bearer T" } });
  w.avanzar(3000);
  const conPedido = w.visible();
  w.pedidos[0].resolver({ ok: true });
  await p; await w.plano();
  w.ponerVista("contenido");
  w.avanzar(100);
  const antesDelRespiro = w.visible();
  w.avanzar(200);
  s.arranque = { alArrancar, conPedido, antesDelRespiro, alFinal: w.visible(), fuera: w.fuera(),
    init: w.pedidos[0].init, url: w.pedidos[0].url };
}

/* Navegar: la vista vuelve a «Cargando…» con un pedido a /api. No aparece
 * antes de 140 ms; después sí. Al terminar se va y avisa otra vez. */
{
  const w = mundo({ vista: "contenido" });
  w.avanzar(3000);
  const quieta = w.visible();
  w.ponerVista("cargando");
  const p = w.fetch("/api/marca/bci?categoria=banca");
  w.avanzar(100);
  const a100 = w.visible();
  w.avanzar(100);
  const a200 = w.visible();
  w.pedidos[0].resolver({ ok: true });
  await p; await w.plano();
  w.ponerVista("contenido");
  w.avanzar(300);
  s.navegar = { quieta, a100, a200, alFinal: w.visible(), fuera: w.fuera() };
}

/* Con contenido a la vista, un pedido secundario no tapa nada. */
{
  const w = mundo({ vista: "contenido" });
  w.avanzar(3000);
  w.fetch("/api/marca/bci/fuentes");
  w.avanzar(1000);
  s.secundario = { visible: w.visible(), montada: w.montada() };
}

/* Lo que no es /api no se cuenta (login, puerta, estáticos). */
{
  const w = mundo({ vista: "cargando" });
  w.avanzar(3000);
  const tras = w.visible();
  w.fetch("/auth/puerta", { method: "POST" });
  w.fetch("/static/app.js");
  w.avanzar(1000);
  s.no_api = { tras_arranque: tras, visible: w.visible(), pedidos: w.pedidos.length };
}

/* Con el login a la vista no tapa nada, ni al arrancar ni con pedidos. */
{
  const w = mundo({ login: true });
  w.avanzar(20);
  const alArrancar = w.visible();
  w.fetch("/api/categorias/orden");
  w.avanzar(500);
  const conPedido = w.visible();
  w.verLogin(false);
  w.avanzar(200);
  s.login = { alArrancar, conPedido, alCerrarLogin: w.visible() };
}

/* Un pedido que falla también la retira (y el error sigue su camino). */
{
  const w = mundo({ vista: "contenido" });
  w.avanzar(3000);
  w.ponerVista("cargando");
  const p = w.fetch("/api/marca/x");
  w.avanzar(200);
  const durante = w.visible();
  w.pedidos[0].resolver(Promise.reject(new Error("red")));
  let error = null;
  try { await p; } catch (e) { error = e.message; }
  await w.plano();
  w.ponerVista("contenido");
  w.avanzar(300);
  const alFinal = w.visible();
  /* El pedido fallido no queda contado: un «Cargando…» sin pedidos no la trae. */
  w.ponerVista("cargando");
  w.avanzar(500);
  s.falla = { durante, error, alFinal, sinPedidos: w.visible() };
}

/* Terminado el fundido se saca del todo (`display: none`) y vuelve al mostrarse otra vez. */
{
  const w = mundo({ vista: "contenido" });
  w.avanzar(3000);
  w.ponerVista("cargando");
  const p = w.fetch("/api/marca/x");
  w.avanzar(200);
  const raiz = () => w.raiz();
  const durante = raiz().style.display || "";
  w.pedidos[0].resolver({ ok: true });
  await p; await w.plano();
  w.ponerVista("contenido");
  w.avanzar(120);
  const enElFundido = raiz().style.display || "";
  w.avanzar(600);
  const tras = raiz().style.display || "";
  w.ponerVista("cargando");
  const p2 = w.fetch("/api/marca/y");
  w.avanzar(200);
  s.fundido = { durante, enElFundido, tras, deNuevo: raiz().style.display || "", visibleDeNuevo: w.visible() };
  w.pedidos[1].resolver({ ok: true });
  await p2;
}

/* Una vista con contenido pero marcada «ocupada» (la ficha mientras carga la comparación) también espera. */
{
  const w = mundo({ vista: "contenido" });
  w.avanzar(3000);
  w.marcarOcupada(true);
  const p = w.fetch("/api/marca/x/cartera");
  w.avanzar(200);
  const ocupada = w.visible();
  w.pedidos[0].resolver({ ok: true });
  await p; await w.plano();
  w.marcarOcupada(false);
  w.avanzar(300);
  s.ocupada = { ocupada, alSoltar: w.visible() };
}

/* La API pública. */
{
  const w = mundo({ vista: "contenido" });
  w.avanzar(3000);
  s.api = { tiene: ["mostrar", "ocultar", "visible"].map((k) => typeof (w.api() || {})[k]) };
}

console.log(JSON.stringify(s));
