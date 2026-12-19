/* Arnés para EJECUTAR el front, no solo parsearlo.
 *
 * Los tests de `test_front.py` leen el texto del JS: sirven para prohibir
 * —que no haya vocabulario de evolución, que no haya cifras escritas a
 * mano— pero no pueden decir si una función corre. Un `grep` de
 * `function tarjetaDeCategoria` pasa igual con el cuerpo roto.
 *
 * Esto monta un DOM mínimo, carga `app.js` tal cual se sirve, y ejecuta las
 * funciones que arman la pantalla contra un payload con la forma real.
 * Imprime JSON por stdout; quien asevera es pytest.
 */
import { readFileSync } from "node:fs";
import vm from "node:vm";

/* ── DOM mínimo ─────────────────────────────────────────────────────────── */

class Nodo {
  constructor(tag) {
    this.tag = tag;
    this.hijos = [];
    this.attrs = {};
    this.className = "";
    this.title = "";
    /* `setProperty` existe: el front pone variables CSS en algunos nodos. */
    this.style = { setProperty(k, v) { this[k] = String(v); }, removeProperty(k) { delete this[k]; } };
    // `dataset` y `href` existen acá porque el front los usa para DECLARAR
    // el estado de una fuente citada: si el DOM falso no los guardara, el
    // test no podría distinguir un enlace de un texto.
    this.dataset = {};
    this.href = null;
    this._texto = "";
    this._html = null;
    const self = this;
    this.classList = {
      add: (c) => { self.className = (self.className + " " + c).trim(); },
      toggle: (c, on) => { if (on) self.classList.add(c); },
      contains: (c) => self.className.split(/\s+/).includes(c),
    };
  }
  set textContent(v) { this._texto = v == null ? "" : String(v); this.hijos = []; }
  get textContent() {
    if (this._html !== null) return this._html.replace(/<[^>]+>/g, "");
    return this._texto + this.hijos.map((h) => (typeof h === "string" ? h : h.textContent)).join("");
  }
  set innerHTML(v) { this._html = v; }
  get innerHTML() { return this._html; }
  append(...xs) { this.hijos.push(...xs); }
  replaceChildren(...xs) { this.hijos = xs; this._texto = ""; }
  setAttribute(k, v) {
    this.attrs[k] = String(v);
    /* `class` por atributo es como se le pone la clase a un nodo SVG
     * —`createElementNS` no tiene `className` escribible—, así que si el
     * DOM falso no lo reflejara, el ícono de empate sería invisible para
     * cualquier búsqueda por clase y el test diría «no hay ícono» con el
     * ícono puesto. */
    if (k === "class") this.className = String(v);
  }
  removeAttribute(k) { delete this.attrs[k]; }
  /* Los gráficos de la ficha cuelgan sus oyentes del elemento (zoom, globos):
   * se guardan, para poder contar que ninguno va al documento. */
  addEventListener(tipo, f) {
    (this.oyentes = this.oyentes || []).push(tipo);
    ((this.manejadores = this.manejadores || {})[tipo] = this.manejadores[tipo] || []).push(f);
  }
  /** Lanza los manejadores de `tipo` registrados con `addEventListener` (y el `on<tipo>` si existe). */
  disparar(tipo, evento = {}) {
    const e = { preventDefault() { this.detenido = true; }, ...evento };
    (this.manejadores?.[tipo] || []).forEach((f) => f(e));
    return e;
  }
  focus() { documento.activeElement = this; }
  replaceWith() {}
  /** Todos los descendientes con una clase dada. */
  porClase(c) {
    const out = [];
    const ver = (n) => {
      if (typeof n === "string") return;
      if (String(n.className).split(/\s+/).includes(c)) out.push(n);
      n.hijos.forEach(ver);
    };
    ver(this);
    return out;
  }
  /** Todos los descendientes con un tag dado. */
  porTag(t) {
    const out = [];
    const ver = (n) => {
      if (typeof n === "string") return;
      if (n.tag === t) out.push(n);
      n.hijos.forEach(ver);
    };
    ver(this);
    return out;
  }
  titulos() {
    const out = [];
    const ver = (n) => {
      if (typeof n === "string") return;
      if (n.title) out.push(n.title);
      n.hijos.forEach(ver);
    };
    ver(this);
    return out;
  }
}

const documento = {
  activeElement: null,
  createElement: (t) => new Nodo(t),
  /* El ícono de empate es SVG y se crea con `createElementNS`. Sin esto el
   * casillero que REEMPLAZA a un logo revienta, que es justamente el
   * casillero que hay que poder mirar. */
  createElementNS: (_ns, t) => new Nodo(t),
  querySelector: () => new Nodo("div"),
  getElementById: () => new Nodo("div"),
};

const contexto = {
  document: documento,
  window: { addEventListener() {}, matchMedia: () => ({ matches: contexto.window.__movil === true }) },
  fetch: async () => ({ ok: true, status: 200, json: async () => ({}) }),
  setTimeout: () => {},
  console,
  Option: function (texto, valor) { const n = new Nodo("option"); n.textContent = texto; n.attrs.value = valor; return n; },
  Math,
  Number,
  String,
  JSON,
  encodeURIComponent,
  URLSearchParams,
};
vm.createContext(contexto);
vm.runInContext(readFileSync("segunlaia/api/panel/static/citas.js", "utf8"), contexto);
vm.runInContext(readFileSync("segunlaia/api/panel/static/app.js", "utf8"), contexto);

/* ── Ejercicio ──────────────────────────────────────────────────────────── */

const payload = JSON.parse(readFileSync(process.argv[2], "utf8"));
const { marcas, superficie, superficieDeDosReactivos, marcaDeSuperficie } = payload;
const f = (n) => contexto[n];

const salida = {};

/* ── Las tarjetas de la grilla ──
 *
 * Lo que se mira acá es QUIÉN quedó en cada casillero del podio, no cuántos
 * casilleros hay. Un test que cuente tres logos pasa igual con la primera,
 * la cuarta y la séptima marca puestas ahí.
 *
 * El texto de cada casillero se devuelve aparte del nombre de la marca,
 * porque la pregunta «¿hay un logo acá?» y la pregunta «¿qué dice?» se
 * responden distinto en el casillero de empate: ahí no hay logo y lo que
 * hay es una cifra del dato, escrita por el servidor. */
/* La grilla de tarjetas ya no existe (la reemplazó la página de rubros, que
 * se mira en un navegador): sin `tarjetaDeCategoria`, no hay tarjetas. */
salida.tarjetas = typeof f("tarjetaDeCategoria") !== "function" ? {} : Object.fromEntries(
  Object.entries(payload.tarjetas || {}).map(([clave, t]) => {
    const art = f("tarjetaDeCategoria")(t);
    const cara = art.hijos[0];
    const dorso = art.hijos[1];
    const leerCasillero = (n) => ({
      clase: n.className,
      /* El cuadro del logo, si lo hay. Su AUSENCIA es la mitad del
       * contrato del casillero de empate. */
      tieneCaja: n.porClase("caja-logo").length > 0,
      tieneIcono: n.porClase("icono-empate").length > 0,
      /* El rótulo del casillero, leído del nodo que lo lleva y no del
       * subárbol entero: el monograma de un logo sin activo son dos
       * iniciales que también son texto, y concatenadas darían «ACACHS».
       * Lo que hay que poder comparar contra el dato es el NOMBRE. */
      texto: (n.porClase("podio-nombre")[0] || n).textContent,
      title: n.title,
    });
    return [clave, {
      categoria: art.dataset.categoria,
      nombre: art.dataset.nombre,
      /* Lo que se LEE en la cara, entero: es sobre esto que se pregunta si
       * hay un puntaje crudo escrito. */
      caraTexto: cara.textContent,
      arriba: (cara.porClase("arriba")[0] || new Nodo("div")).hijos.map(leerCasillero),
      abajo: (cara.porClase("abajo")[0] || new Nodo("div")).hijos.map(leerCasillero),
      /* El dorso: todas las marcas de la categoría, en filas. */
      filas: dorso.porClase("fila").length,
      dorsoTexto: dorso.textContent,
      expandido: cara.porClase("voltear")[0]?.attrs["aria-expanded"],
    }];
  }),
);

/* El encabezado de corrida: el TEXTO lo escribe el servidor y el front
 * solo lo pinta, igual que el rótulo. Lo que se ejercita acá es la
 * degradación — qué hace la pantalla cuando el dato no viene. */
salida.corrida = Object.fromEntries(
  Object.entries(payload.corridas || {}).map(([clave, c]) => {
    const n = new Nodo("p");
    n.textContent = "—";
    const antes = documento.querySelector;
    documento.querySelector = () => n;
    f("pintarCorrida")(c);
    documento.querySelector = antes;
    return [clave, { texto: n.textContent, oculto: n.hidden === true }];
  }),
);

const normal = marcas.find((m) => !m.puntaje.cero_medido);
const cero = marcas.find((m) => m.puntaje.cero_medido);

const filaNormal = f("filaMarca")(normal);
salida.filaNormal = { texto: filaNormal.textContent, titulos: filaNormal.titulos() };

const filaCero = f("filaMarca")(cero);
salida.filaCero = {
  texto: filaCero.textContent,
  ceroMarcado: filaCero.porClase("cero-medido").length,
  titulos: filaCero.titulos(),
};

const conLogo = f("cuadroMarca")({ archivo: "x.png", provisorio: false, iniciales: "XX", color: "#123456" }, "Equis");
const provisorio = f("cuadroMarca")({ archivo: "x.png", provisorio: true, motivo: "isotipo en vez del logotipo", iniciales: "XX", color: "#123456" }, "Equis");
const sinLogo = f("cuadroMarca")({ archivo: null, provisorio: false, iniciales: "MS", color: "#abcdef" }, "Mutual de Seguridad");
/* Los dos papeles del tile, y el cruce con `provisorio`. Son propiedades
 * independientes: un activo puede necesitar papel oscuro y además estar sin
 * confirmar, y las dos señales tienen que convivir en el mismo nodo. */
const enOscuro = f("cuadroMarca")({ archivo: "x.png", fondo: "oscuro", provisorio: false, iniciales: "XX", color: "#123456" }, "Equis");
const enClaro = f("cuadroMarca")({ archivo: "x.png", fondo: "claro", provisorio: false, iniciales: "XX", color: "#123456" }, "Equis");
const oscuroProvisorio = f("cuadroMarca")({ archivo: "x.png", fondo: "oscuro", provisorio: true, motivo: "isotipo", iniciales: "XX", color: "#123456" }, "Equis");
const monoOscuro = f("cuadroMarca")({ archivo: null, fondo: "oscuro", provisorio: false, iniciales: "MS", color: "#abcdef" }, "Mutual de Seguridad");
salida.logos = {
  conLogo: { clase: conLogo.className, hijo: conLogo.hijos[0]?.tag, src: conLogo.hijos[0]?.src },
  provisorio: { clase: provisorio.className, title: provisorio.title },
  sinLogo: { clase: sinLogo.className, hijo: sinLogo.hijos[0]?.tag, texto: sinLogo.textContent },
  // `fondo` ausente: el payload viejo o un activo sin medir. Tiene que caer
  // al papel claro, que es lo que el panel hacía antes.
  sinFondo: { claseImg: conLogo.hijos[0]?.className },
  enOscuro: { claseImg: enOscuro.hijos[0]?.className, claseCaja: enOscuro.className },
  enClaro: { claseImg: enClaro.hijos[0]?.className },
  oscuroProvisorio: {
    claseImg: oscuroProvisorio.hijos[0]?.className,
    claseCaja: oscuroProvisorio.className,
    title: oscuroProvisorio.title,
  },
  monogramaConFondoOscuro: {
    hijo: monoOscuro.hijos[0]?.tag,
    claseHijo: monoOscuro.hijos[0]?.className,
  },
};

const bloque = f("bloqueSuperficie")(superficie, marcaDeSuperficie);
salida.superficie = {
  texto: bloque.textContent,
  pastillas: bloque.porClase("pastilla").length,
  llenas: bloque.porClase("llena").length,
  separadores: bloque.porClase("sep").length,
  titulos: bloque.titulos(),
};

/* La MISMA función con una superficie de dos reactivos. El separador entre
 * pastillas y el chip de concentración son la rama que el corpus de D1 ya no
 * alcanza, y que `bloqueSuperficie` tiene que seguir dibujando: el número de
 * reactivos sale del payload, no de un `=== 2` escrito en el front. */
const bloqueDos = f("bloqueSuperficie")(superficieDeDosReactivos, marcaDeSuperficie);
salida.superficieDeDosReactivos = {
  texto: bloqueDos.textContent,
  pastillas: bloqueDos.porClase("pastilla").length,
  llenas: bloqueDos.porClase("llena").length,
  separadores: bloqueDos.porClase("sep").length,
  titulos: bloqueDos.titulos(),
};

/* Las fuentes citadas, que es donde vive el defecto de los redirectores:
 * lo que importa no es qué TEXTO sale sino si sale como ENLACE y a dónde
 * apunta. Leer el JS no lo distingue — con el defecto puesto y sin él hay
 * un `el("a", …)` en el archivo. */
salida.fuentes = f("listaDeFuentes")(payload.fuentes).porTag("li").map((li) => {
  const a = li.porTag("a")[0] || null;
  const nota = li.porClase("resolucion")[0] || null;
  return {
    texto: li.textContent.trim(),
    esEnlace: !!a,
    href: a ? a.href : null,
    etiqueta: nota ? nota.textContent : null,
    esDominio: !!li.porClase("dominio").length,
    resolucion: nota ? nota.dataset.resolucion : null,
    titulos: li.titulos(),
  };
});

/* ── Grupos y marcas en varias categorías ──
 *
 * `verMarca` se reemplaza por un registro de llamadas: lo que importa es
 * CON QUÉ categoría se la invoca desde cada click, no que pinte. */
if (payload.fichaDeGrupo && payload.fichaDeGrupo.pantallas) {
  /* Las pantallas REALES (`verMarca`, `verCelda`) contra payloads del
   * servidor, con `pedir` sustituido por un registro de URLs: lo que se
   * mira es QUÉ se pide, con qué categoría, y qué queda en la barra. */
  const P = payload.fichaDeGrupo.pantallas;
  const pedidas = [];
  contexto.pedir = async (url) => {
    /* La sección «Fuentes citadas» se pide aparte y no es lo que miran estas
     * pantallas: se deja fallar (la ficha sigue entera) y no se anota. */
    if (url.endsWith("/fuentes") || url.includes("/cualitativa") || url.startsWith("/api/categoria/")) throw new Error("sin payload");
    pedidas.push(url);
    if (!(url in P)) throw new Error("sin payload para " + url);
    return P[url];
  };
  contexto.location = { hash: "" };
  contexto.history = { replaceState() {} };
  const memo = {};
  documento.querySelector = (sel) => (memo[sel] = memo[sel] || new Nodo("div"));
  const tick = () => new Promise((r) => setImmediate(r));
  const pant = {};
  await f("verMarca")("b", "c2");
  pant.fichaEnVarias = { pedida: pedidas[pedidas.length - 1], hash: contexto.location.hash };
  /* La ficha ya no enlaza al detalle por plataforma: la vista de una
   * plataforma se abre con su función de navegación, con la categoría en
   * curso (lo que hacía ese enlace). */
  await f("verCelda")("b", "chatgpt", P["/api/marca/b?categoria=c2"], "c2");
  await tick();
  pant.celda = { pedida: pedidas[pedidas.length - 1], hash: contexto.location.hash };
  const miga = memo["#migas"].porTag("button").find((b) => b.textContent === "Marca B");
  miga.onclick();
  await tick();
  pant.vueltaALaFicha = { pedida: pedidas[pedidas.length - 1], hash: contexto.location.hash };
  await f("verMarca")("a", null);
  pant.fichaDeUna = { pedida: pedidas[pedidas.length - 1], hash: contexto.location.hash };
  await f("verCelda")("a", "chatgpt", P["/api/marca/a"], null);
  await tick();
  pant.celdaDeUna = { pedida: pedidas[pedidas.length - 1], hash: contexto.location.hash };
  await f("verMarca")("puro", null);
  const vista = memo["#vista"];
  pant.grupoPuro = {
    hash: contexto.location.hash,
    texto: vista.textContent,
    sinAraña: vista.porClase("arana").length === 0 && !vista.textContent.includes("Por superficie"),
    migas: memo["#migas"].textContent,
  };
  salida.pantallas = pant;
}

if (payload.fichaDeGrupo) {
  const llamadas = [];
  contexto.verMarca = (b, c) => { llamadas.push([b, c === undefined ? null : c]); };
  const g = f("bloqueDeGrupo")(payload.fichaDeGrupo.grupo);
  const filas = g.porClase("gfila");
  filas[0].porTag("button")[0].onclick();
  /* Los botones de categoría viven en la cabecera de la ficha: uno por
   * categoría de la marca, el de la actual deshabilitado. */
  const cabecera = (cats) => f("cabeceraDeMarca")({
    nombre: "Marca B", logo: { iniciales: "MB", color: "x" }, categoria: { nombre: "c" },
    categorias_de_la_marca: cats,
  }, "b");
  const otras = cabecera(payload.fichaDeGrupo.categoriasDeLaMarca);
  const botones = otras.porTag("button");
  botones.filter((b) => !b.disabled).forEach((b) => b.onclick());
  const fila = (m) => { const n = f("filaMarca")(m); n.onclick(); return n; };
  fila(payload.fichaDeGrupo.marcaEnVarias);
  fila(payload.fichaDeGrupo.marcaEnUna);
  /* El botón «Ver las N respuestas» de cada superficie: con qué categoría
   * abre la celda, según la marca esté en varias categorías o en una. */
  const celdas = [];
  contexto.verCelda = (b, p, _m, c) => { celdas.push([b, p, c === undefined ? null : c]); };
  const botonDeSuperficie = (d) => {
    const n = f("bloqueSuperficie")(d.superficies[0], d);
    n.porClase("celdas-drill")[0].porTag("button")[0].onclick();
  };
  const P = payload.fichaDeGrupo.pantallas;
  botonDeSuperficie(P["/api/marca/b?categoria=c2"]);
  botonDeSuperficie(P["/api/marca/a"]);
  salida.grupo = {
    celdas,
    texto: g.textContent,
    filas: filas.length,
    avisos: g.porClase("f-aviso").map((n) => n.textContent),
    otrasHay: botones.length > 0,
    otrasBotones: botones.map((b) => ({ texto: b.textContent, deshabilitado: !!b.disabled })),
    sinOtras: cabecera([]).porTag("button").length === 0,
    llamadas,
    rutas: {
      marca: f("hashARuta")("#/marca/b?categoria=c2"),
      marcaSola: f("hashARuta")("#/marca/b"),
      celda: f("hashARuta")("#/marca/b/superficie/chatgpt?categoria=c2"),
      aHashMarca: f("rutaAHash")({ vista: "marca", categoria: "c2", brand_id: "b", plataforma: null }),
      aHashMarcaSola: f("rutaAHash")({ vista: "marca", categoria: null, brand_id: "b", plataforma: null }),
      aHashCelda: f("rutaAHash")({ vista: "celda", categoria: "c2", brand_id: "b", plataforma: "chatgpt" }),
    },
  };
}

/* ── Confiabilidad: barra con el cero al medio, cifra con signo, frase ──
 *
 * Las pantallas REALES (`verMarca`) contra payloads del servidor, con
 * `pedir` sustituido. Se leen los ESTILOS de la barra (dónde empieza y cuánto
 * mide), no solo el texto: una barra puesta del lado equivocado dice lo
 * mismo en palabras. */
if (payload.confiabilidad) {
  const P = payload.confiabilidad.pantallas;
  contexto.pedir = async (url) => {
    if (!(url in P)) throw new Error("sin payload para " + url);
    return P[url];
  };
  contexto.location = { hash: "" };
  contexto.history = { replaceState() {} };
  const memo = {};
  documento.querySelector = (sel) => (memo[sel] = memo[sel] || new Nodo("div"));
  /* Las barras con el cero al medio: dónde empieza y cuánto mide el relleno,
   * y dónde está la marca del promedio. Se leen los ESTILOS, no el texto. */
  const barras = (n) => n.porClase("signo-p").map((b) => {
    const i = b.hijos.find((h) => h.tag === "i" && h.className === "esc") || null;
    const m = b.hijos.find((h) => h.tag === "i" && h.className === "prom") || null;
    return { left: i ? i.style.left : null, width: i ? i.style.width : null, marca: m ? m.style.left : null };
  });
  const una = (n, c) => (n && n.porClase(c)[0] ? n.porClase(c)[0].textContent : null);
  const out = {};
  for (const [clave, [bid, cat]] of Object.entries(payload.confiabilidad.rutas)) {
    memo["#vista"] = new Nodo("div");
    await f("verMarca")(bid, cat);
    const v = memo["#vista"];
    const t = v.porClase("card").find((c) => c.porTag("h3")[0] && c.porTag("h3")[0].textContent === "Confiabilidad") || null;
    out[clave] = {
      texto: v.textContent,
      tarjeta: t ? t.textContent : null,
      cifra: una(t, "n"),
      frase: una(t, "frase"),
      ayudaDeLaTarjeta: t ? t.porClase("f-ayuda").map((n) => n.textContent) : [],
      barrasDeLaTarjeta: t ? barras(t) : [],
      sinDatoDeLaTarjeta: t ? t.porClase("sin").map((n) => n.textContent) : [],
      barras: barras(v),
      ayuda: v.porClase("f-ayuda").map((n) => n.textContent),
      filasDeGrupo: v.porClase("gfila").map((n) => ({
        texto: n.textContent,
        cifra: una(n, "v"),
        barras: barras(n),
      })),
      arana: v.porClase("arana").length,
      aranaEnLaTarjeta: t ? t.porClase("arana").length : 0,
    };
  }
  /* Barras por plataforma con el promedio de la categoría, sobre datos fijos. */
  const sups = [
    { id: "p", nombre: "P", puntaje: 80, presencia: 100, peso: 0.3, peso_texto: null },
    { id: "q", nombre: "Q", puntaje: -20, presencia: 100, peso: 0.3, peso_texto: null },
    { id: "r", nombre: "R", puntaje: null, presencia: null, peso: 0.3, peso_texto: null },
  ];
  const conPromedio = f("barrasPorPlataforma")(sups, { puntaje: 10, marcas: 3,
    superficies: [{ id: "p", puntaje: 30 }, { id: "q", puntaje: -40 }] });
  const sinPromedio = f("barrasPorPlataforma")(sups, null);
  out.escalas = Object.fromEntries([[18], [19], [20], [10], [45], [60], [0]].map((v) => [String(v), f("escalaDelRadar")([v, []])]));
  const imagen = (logo) => f("cuadroMarca")(logo, "Marca").porTag("img")[0];
  out.logos = {
    conUrl: imagen({ archivo: "a.png", url: "https://recursos.ejemplo/logos/a.png?v=7", iniciales: "A", color: "x" }).src,
    sinUrl: imagen({ archivo: "a b.png", iniciales: "A", color: "x" }).src,
  };
  const cuenta = (c) => f("conteoDeMenciones")(c);
  out.conteo = {
    sin: f("conteoDeMenciones")(null),
    con: cuenta({ a_favor: 12, neutras: 5, en_contra: 2, pendientes: 3 }).textContent,
    sinPendientes: cuenta({ a_favor: 12, neutras: 1, en_contra: 0, pendientes: 0 }).textContent,
  };
  out.directas = { conPromedio: barras(conPromedio), sinPromedio: barras(sinPromedio),
    sinDato: conPromedio.porClase("sin").map((n) => n.textContent) };
  salida.confiabilidad = out;
}

/* ── «Fuentes citadas»: la sección se pide aparte de la ficha ──
 *
 * Se ejecuta `tarjetaDeFuentes` con `pedir` sustituido: lo que se mira es qué
 * queda dibujado (barras, anchos, tabla), qué pasa cuando el servidor o la red
 * fallan, que la ficha siga entera, y que una respuesta que llega tarde de OTRA
 * ficha no se pinte. */
if (payload.origenes) {
  const F = payload.origenes;
  const tick = () => new Promise((r) => setImmediate(r));
  const leer = (n) => {
    const filas = n.porClase("ley");
    const segmentos = n.porClase("apilada")[0] ? n.porClase("apilada")[0].hijos : [];
    const encab = (n.porTag("tr")[0] || new Nodo("tr")).hijos.map((h) => h.textContent);
    return {
      texto: n.textContent,
      filas: filas.length,
      segmentos: segmentos.map((x) => x.style.flex),
      sinCitas: filas.filter((f) => f.textContent.includes("0 · 0,0 %")).length,
      detalle: n.porClase("mas").length,
      detalleEs: (n.porClase("mas")[0] || {}).tag || null,
      titulos: n.titulos(),
      encabezados: encab,
      filasDeTabla: n.porTag("tr").length,
      reintento: n.porTag("button").filter((b) => b.textContent === "Intentar de nuevo").length,
    };
  };
  const out = {};
  for (const [clave, datos] of Object.entries({ ok: F.ok, sin: F.sin, sinOficiales: F.sinOficiales })) {
    contexto.pedir = async () => datos;
    const c = f("tarjetaDeFuentes")("a");
    await tick();
    out[clave] = leer(c);
  }
  /* La dirección que se pide: el identificador viaja codificado. */
  const urls = [];
  contexto.pedir = async (u) => { urls.push(u); return F.ok; };
  f("tarjetaDeFuentes")("a b/c");
  await tick();
  out.urls = urls;
  /* El servidor contesta con su sobre de error: el mensaje ya está en llano. */
  contexto.pedir = async () => {
    const e = new Error(F.mensajeFalla); e.codigo = "internal"; e.status = 500; throw e;
  };
  let c = f("tarjetaDeFuentes")("a");
  await tick();
  out.falla = leer(c);
  /* …y la ficha entera sigue ahí aunque la sección falle. */
  contexto.location = { hash: "" };
  contexto.history = { replaceState() {} };
  const memo = {};
  documento.querySelector = (sel) => (memo[sel] = memo[sel] || new Nodo("div"));
  contexto.pedir = async (url) => {
    if (url.endsWith("/fuentes")) {
      const e = new Error(F.mensajeFalla); e.codigo = "internal"; e.status = 500; throw e;
    }
    return F.ficha;
  };
  await f("verMarca")("a", null);
  await tick();
  const v = memo["#vista"].textContent;
  out.falla.fichaEntera = v.includes("Cómo aparece frente a su rubro") && v.includes("Fuentes citadas");
  /* Un corte de red: el navegador dice «Failed to fetch» en inglés. */
  contexto.pedir = async () => { throw new TypeError("Failed to fetch"); };
  c = f("tarjetaDeFuentes")("a");
  await tick();
  out.red = leer(c);
  /* Reintentar vuelve a pedir y pinta. */
  let pedidas = 0;
  contexto.pedir = async () => {
    pedidas += 1;
    if (pedidas === 1) { const e = new Error(F.mensajeFalla); e.codigo = "internal"; throw e; }
    return F.ok;
  };
  c = f("tarjetaDeFuentes")("a");
  await tick();
  c.porTag("button").find((b) => b.textContent === "Intentar de nuevo").onclick();
  await tick();
  out.reintento = { pedidas, filas: leer(c).filas };
  /* Una respuesta tardía de la ficha anterior no pisa a la nueva. */
  let soltar;
  const lenta = new Promise((r) => { soltar = r; });
  contexto.pedir = () => lenta;
  const vieja = f("tarjetaDeFuentes")("a");
  contexto.pedir = async () => F.sin;
  f("tarjetaDeFuentes")("b");
  await tick();
  soltar(F.ok);
  await tick();
  out.tardia = { pintada_en_la_ficha_vieja: leer(vieja).filas > 0 };
  salida.origenes = out;
}

/* ── La zona cualitativa: orden de las secciones y columnas vacías ──
 * `payload.cualitativa` es lo que arma el servidor (`ficha_para_pantalla`)
 * para una cuenta de la organización y para un invitado, en una marca donde ningún
 * atributo llega a la mitad de las respuestas. */
if (payload.cualitativa) {
  const leerZona = (datos) => f("pintarCualitativa")(datos).map((n) => ({
    titulo: n.porTag("h2")[0] ? n.porTag("h2")[0].textContent : null,
    separador: n.attrs.role === "separator",
    vacios: n.porClase("f-vacio").map((v) => v.textContent),
    filas: n.porTag("tr").length,
    // Atributos y defectos: un tema por fila, con un punto por respuesta a cada lado del eje.
    temas: n.porClase("cq-pt-fila").length,
    bajada: n.porClase("sec-cab")[0]?.porTag("p")[0]?.textContent ?? null,
    puntosPorFila: n.porClase("cq-pt-fila").map((fl) => ({
      tema: fl.porClase("cq-bal-tema")[0].textContent,
      menos: fl.porClase("izq")[0].porClase("cq-pt").length,
      mas: fl.porClase("der")[0].porClase("cq-pt").length,
      numeros: [fl.porClase("izq")[0].porClase("cq-pt-n")[0].textContent, fl.porClase("der")[0].porClase("cq-pt-n")[0].textContent],
      paradasDeTab: fl.porClase("cq-pt").filter((b) => b.tabIndex === 0).length,
    })),
    detalle: n.porClase("cq-bal-det")[0] ? n.porClase("cq-bal-det")[0].textContent : null,
    // Episodios: texto de la columna «Atribución» por episodio (sin otras celdas).
    atribuciones: Object.fromEntries(n.porTag("tr").filter((tr) => tr.porTag("td").length >= 5)
      .map((tr) => [tr.porTag("b")[0] ? tr.porTag("b")[0].textContent : "", tr.porTag("td")[4].textContent])),
    // Episodios en el orden en que se pintan, y el aviso de ítems ocultos.
    orden: n.porTag("tr").filter((tr) => tr.porTag("td").length >= 5)
      .map((tr) => (tr.porTag("b")[0] ? tr.porTag("b")[0].textContent : "")),
    notas: n.porClase("nota-ocultos").map((v) => v.textContent),
  }));
  salida.cualitativa = Object.fromEntries(Object.entries(payload.cualitativa).map(([k, v]) => [k, leerZona(v)]));
}

/* ── Atributos y defectos con puntos: el clic cambia la cita y el teclado recorre la fila ──
 * `payload.puntos` es lo que arma el servidor para una marca con respuestas de los dos signos. */
if (payload.puntos) {
  const sec = f("pintarCualitativa")(payload.puntos).find((n) => n.porTag("h2")[0]?.textContent === "Atributos y defectos");
  const aria = () => ({ aria: documento.activeElement?.attrs["aria-label"] ?? null, tab: documento.activeElement?.tabIndex });
  const detalle = () => (sec.porClase("cq-bal-det")[0] ? sec.porClase("cq-bal-det")[0].textContent : "");
  const ranura = sec.porClase("cq-det-ranura")[0], instruccion = sec.porClase("cg-instruccion")[0];
  const pulsados = () => sec.porClase("cq-pt").filter((b) => b.attrs["aria-pressed"] === "true").length;
  const fila = sec.porClase("cq-pt-fila").find((fl) => fl.porClase("cq-bal-tema")[0].textContent === "Precio");
  const rojos = fila.porClase("izq")[0].porClase("cq-pt"), verdes = fila.porClase("der")[0].porClase("cq-pt");
  const out = { inicial: detalle(), pulsadosAlInicio: pulsados(), ranuraOcultaAlInicio: ranura?.hidden === true,
    recuadrosDeIndicacion: sec.porClase("cg-instruccion").length, instruccionTexto: instruccion?.textContent ?? null,
    instruccionAlInicio: instruccion ? instruccion.hidden !== true : false, paradasAlInicio: sec.porClase("cq-pt-fila").map((fl) => fl.porClase("cq-pt").filter((b) => b.tabIndex === 0).length) };
  const clic = (b) => { b.onclick(); b.disparar("click"); };   // como el navegador: onclick y los oyentes
  clic(rojos[1]); out.trasClicRojo = detalle(); out.pulsadosTrasRojo = pulsados();
  clic(verdes[0]); out.trasClicVerde = detalle();
  out.ranuraOcultaTrasClic = ranura?.hidden === true; out.instruccionTrasClic = instruccion ? instruccion.hidden !== true : false;
  // Teclado: un solo lugar de tabulación por fila; las flechas recorren los puntos de izquierda a derecha.
  const visuales = [...rojos.slice().reverse(), ...verdes];
  out.paradas = fila.porClase("cq-pt").filter((b) => b.tabIndex === 0).length;
  out.paradaTrasClic = visuales.findIndex((b) => b.tabIndex === 0);
  visuales[0].focus();
  const flecha = (b, key) => b.disparar("keydown", { key });
  flecha(visuales[0], "ArrowRight"); out.der1 = visuales.findIndex((b) => b === documento.activeElement);
  flecha(visuales[1], "ArrowRight"); out.der2 = visuales.findIndex((b) => b === documento.activeElement);
  flecha(visuales[2], "End"); out.fin = visuales.findIndex((b) => b === documento.activeElement);
  flecha(visuales[visuales.length - 1], "ArrowRight"); out.mas_alla_del_fin = visuales.findIndex((b) => b === documento.activeElement);
  flecha(visuales[visuales.length - 1], "Home"); out.inicio = visuales.findIndex((b) => b === documento.activeElement);
  flecha(visuales[0], "ArrowLeft"); out.mas_alla_del_inicio = visuales.findIndex((b) => b === documento.activeElement);
  out.paradasAlFinal = fila.porClase("cq-pt").filter((b) => b.tabIndex === 0).length;
  out.total = visuales.length;
  out.etiquetas = rojos.map((b) => b.attrs["aria-label"]);
  const e = flecha(visuales[0], "a"); out.otraTeclaNoSeConsume = !e.detenido;
  out.flechaConsumida = flecha(visuales[0], "ArrowRight").detenido === true;
  out.temasEnOrden = sec.porClase("cq-pt-fila").map((fl) => fl.porClase("cq-bal-tema")[0].textContent);
  out.cabeceras = sec.porClase("cq-bal-ley")[0].textContent;
  out.rotuloDeLaFila = fila.attrs["aria-label"];
  salida.puntos = out;
  /* En el teléfono (≤ 620 px) la cita es una tarjeta flotante con X: se cierra con la X o con Escape y el foco va y vuelve. */
  const vista = (movil) => {
    contexto.window.__movil = movil;
    const sc = f("pintarCualitativa")(payload.puntos).find((n) => n.porTag("h2")[0]?.textContent === "Atributos y defectos");
    const fl = sc.porClase("cq-pt-fila").find((r) => r.porClase("cq-bal-tema")[0].textContent === "Precio");
    const rj = fl.porClase("izq")[0].porClase("cq-pt"), vd = fl.porClase("der")[0].porClase("cq-pt");
    const ra = sc.porClase("cq-det-ranura")[0], cont = sc.porClase("cq-balanza")[0];
    const marcados = () => sc.porClase("cq-pt").filter((b) => b.attrs["aria-pressed"] === "true").length;
    const texto = () => (sc.porClase("cq-bal-det")[0] ? sc.porClase("cq-bal-det")[0].textContent : "");
    const clicAbre = (b) => { b.onclick(); b.disparar("click"); };
    const o = {};
    documento.activeElement = null;
    clicAbre(rj[1]);
    o.abierta = ra.hidden === false;
    o.focoEnLaTarjeta = documento.activeElement === sc.porClase("cq-bal-det")[0];
    const x = sc.porClase("cq-det-cerrar");
    o.botonesCerrar = x.length;
    o.etiquetaCerrar = x[0]?.attrs["aria-label"] ?? null;
    o.textoAbierta = texto();
    clicAbre(vd[0]); o.otroPunto = texto(); o.marcadosConOtro = marcados();
    if (x[0]) { x[0].onclick(); }
    o.cerradaConX = ra.hidden === true; o.marcadosTrasX = marcados();
    const ins = sc.porClase("cg-instruccion")[0]; o.instruccionTrasX = ins ? ins.hidden !== true : false;
    o.focoVuelveAlPunto = documento.activeElement === vd[0];
    clicAbre(rj[0]);
    const esc = cont.disparar("keydown", { key: "Escape" });
    o.cerradaConEscape = ra.hidden === true; o.marcadosTrasEscape = marcados();
    o.instruccionTrasEscape = ins ? ins.hidden !== true : false;
    o.focoVuelveTrasEscape = documento.activeElement === rj[0]; o.escapeConsumido = esc.detenido === true;
    clicAbre(rj[1]); o.instruccionAbierta = ins ? ins.hidden !== true : false;
    clicAbre(rj[2]); o.otraTecla = (cont.disparar("keydown", { key: "a" }), ra.hidden === false);
    return o;
  };
  salida.puntosMovil = vista(true);
  salida.puntosEscritorio = vista(false);
  contexto.window.__movil = false;
}

/* ── «¿Conviene?»: la pregunta exacta bajo el selector de mirada ──
 * Se ejecuta `cajaConviene` con lo que arma el servidor y se pulsa cada botón. */
if (payload.conviene) {
  const caja = f("cajaConviene")(payload.conviene);
  const pregunta = () => caja.porClase("cq-lente-pregunta")[0];
  const botones = caja.porClase("cg-seg-op");
  const inicial = pregunta().textContent;
  botones[1].onclick();
  const tras = pregunta().textContent;
  /* Sin texto para la mirada: el párrafo queda oculto y vacío (sin placeholder). */
  const sinTexto = JSON.parse(JSON.stringify(payload.conviene));
  sinTexto.conviene.lentes[1].pregunta = null;
  const caja2 = f("cajaConviene")(sinTexto);
  caja2.porClase("cg-seg-op")[1].onclick();
  const p2 = caja2.porClase("cq-lente-pregunta")[0];
  salida.conviene = {
    botones: botones.map((b) => b.textContent),
    pregunta_inicial: inicial, pregunta_tras_clic: tras,
    oculta_sin_texto: p2.hidden === true && p2.textContent === "",
  };
}

/* Una barra por plataforma de cada signo: qué esquinas redondea. Los datos
 * de los arneses de navegador no traen negativos, así que se pinta aquí. */
salida.esquinasDeBarra = [-40, 40].map((v) => {
  const pista = new Nodo("div");
  f("pintarSerieDeBarra")(pista, v, false, "prueba");
  const i = pista.hijos[0];
  return { v, radio: i.style.borderRadius, izquierda: i.style.left, ancho: i.style.width };
});

/* La franja con dos rótulos que chocan en el medio: la comparada sube y la
 * marca se ancla a la izquierda, lejos de la rayita de la comparada. */
salida.rotulosFranja = (() => {
  const ranking = [{ id: "a", nombre: "Banco de Chile", puntaje: 50, puesto: 2 },
    { id: "b", nombre: "Bci", puntaje: 52, puesto: 1 }, { id: "c", nombre: "Otra", puntaje: 10, puesto: 3 }];
  const fr = f("franjaDeFicha")(ranking, "a", false, { vs: { id: "b" }, cartera: [] }, "vis");
  const a = (c) => fr.porClase(c)[0].attrs;
  return { yo: a("rot-yo"), comparada: a("rot-comparada") };
})();

/* El brillo del medidor: una luz que viaja por el arco en tramos finos; un
 * arco corto no la lleva. Visibilidad 5 (arco de ~8 px) y 80 (~226 px). */
salida.brillo = [5, 80].map((v) => {
  const svg = new Nodo("svg");
  f("pintarSeriesDelReloj")(svg, [{ valor: v }], false, "vis");
  const g = svg.porClase("progreso-brillo")[0];
  return { v, hay: !!g, tramos: g ? g.porClase("brillo-tramo").length : 0, puntas: g ? g.porClase("brillo-punta").length : 0,
    conTrazo: g ? g.porClase("brillo-tramo").every((t) => !!t.attrs.d) && g.porClase("brillo-punta").every((t) => /A/.test(t.attrs.d || "")) : false };
});

/* «¿Cómo se lee este indicador?» de las dos dimensiones con signo. */
salida.ayudasConSigno = ["ayudaDeConfiabilidad", "ayudaDeRecomendacion"].map((n) => {
  const d = f(n)();
  return { resumen: d.porTag("summary")[0].textContent, texto: d.textContent,
    columnas: d.porTag("th").map((t) => t.textContent), filas: d.porTag("tbody")[0].hijos.length };
});

/* Los sitios y cuentas oficiales: totales de la marca y del grupo, y la lista
 * de las marcas del grupo con más registros primero. */
salida.oficiales = (() => {
  const F = { oficiales: { sitios: 2, cuentas: 1, del_grupo: { sitios: 5, cuentas: 4 } },
    oficiales_por_marca: [{ nombre: "Beta", sitios: 0, cuentas: 0 }, { nombre: "Alfa", sitios: 1, cuentas: 3 }, { nombre: "Gama", sitios: 1, cuentas: 3 }] };
  const n = f("oficialesDeFicha")(F);
  return {
    totales: n.porClase("ofi-tot").map((t) => t.textContent),
    marcas: n.porClase("ofi-marca").map((m) => ({ texto: m.textContent, vacia: String(m.className).includes("vacia") })),
    ceros: n.porClase("cero").length,
  };
})();

/* La tabla de la araña: el mayor de cada fila va en negrita, comparando a un
 * decimal; con empate arriba, ninguno. Columnas: marca, comparada, detrás. */
salida.mayorDeLaFila = (() => {
  const ejes = [{ nombre: "A", valor: 40 }, { nombre: "B", valor: 30 }, { nombre: "C", valor: 50.04 }, { nombre: "D", valor: null }];
  const comparada = { superficies: [{ puntaje: 20 }, { puntaje: 35 }, { puntaje: 50.01 }, { puntaje: 10 }] };
  const detras = { superficies: [{ puntaje: 10 }, { puntaje: 36 }, { puntaje: 1 }, { puntaje: 5 }] };
  const t = f("tablaDeArana")(ejes, { nombre: "M" }, detras, comparada);
  return t.porTag("tbody")[0].hijos.map((fila) => fila.hijos.filter((c) => String(c.className).includes("arana-val"))
    .map((c) => String(c.className).split(/\s+/).includes("gana")));
})();

/* Las diferencias de puntaje, para pares de cifras dados: lo que dice el
 * reloj («+N pts sobre/bajo el promedio» o «sobre/bajo <comparada>»), la frase
 * de comparación y el signo de `conSigno`. Cada par viaja con las cifras que
 * se ven, para que quien asevera las reste. */
/* `const` de nivel superior no cuelga del contexto: se lee por nombre. */
const g = (n) => vm.runInContext(n, contexto);
const PARES_DE_DIFERENCIA = [[68.04, 56.06], [56.06, 68.04], [68.0, 68.04], [10.04, 10.0],
  [-3.05, 0], [0, -3.05], [3.05, 0], [-3.04, -3.15], [12.34, 12.26], [50.05, 49.95], [1000.04, 999.96]];
salida.diferencias = PARES_DE_DIFERENCIA.map(([a, b]) => {
  const lee = (r) => r.porClase("dif")[0];
  const sobrePromedio = lee(f("relojDeFicha")(a, false, "Visibilidad", g("fmt")(a), { puntaje: b }, null));
  const contraOtra = lee(f("relojDeFicha")(a, false, "Visibilidad", g("fmt")(a), null, { nombre: "Otra", valor: b }));
  const frase = f("fraseDeComparacion")("Analista-1", a, null, { nombre: "Analista-2", valor: b }, null, "vis", "Visibilidad");
  return { a, b, cifraA: g("fmt")(a), cifraB: g("fmt")(b),
    promedio: sobrePromedio ? sobrePromedio.textContent : null,
    comparada: contraOtra ? contraOtra.textContent : null,
    frase: frase.textContent };
});
salida.signos = [-0.04, -0.049, 0.04, 0.0, -0.05, 0.05, -3.05, 3.05, -0.06, 0.06].map((v) => ({ v, texto: g("conSigno")(v) }));

process.stdout.write(JSON.stringify(salida, null, 1));
