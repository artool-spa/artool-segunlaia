/* Las respuestas de la IA sobre una marca, tal como las escribió cada
 * plataforma: `#/marca/<id>/respuestas`.
 *
 * Se carga después de `app.js` y usa sus utilidades (`pedir`, `nodo`,
 * `migas`, `publicar`, `rutaAHash`, `enlaceRoto`, `seccion`, `boton`). Lo
 * único que `app.js` sabe de esta página es su dirección y la sección de
 * entrada al final de la zona pública de la ficha.
 *
 * Reglas de esta página:
 *
 * 1. **El catálogo lo decide el servidor.** Qué plataformas hay, en qué
 *    orden, qué preguntas existen para esta cuenta y en qué plataformas hay
 *    respuestas viene de `/respuestas/opciones`. Este archivo no filtra
 *    preguntas ni sabe cuáles son privadas: si una pregunta no está en el
 *    catálogo, para esta pantalla no existe.
 * 2. **Una pregunta que no está en el catálogo es un enlace roto genérico**,
 *    con la misma frase que un `not_found` de la pregunta: el servidor
 *    responde 404 también a una pregunta privada pedida sin cuenta de la organización,
 *    y decir «esa pregunta es privada» revelaría que existe.
 * 3. **Todo pedido pasa por `pedir`**, como en el resto del panel. Un 403
 *    solo significa «esta cuenta perdió el acceso» y `pedir` reacciona igual
 *    que en cualquier otra llamada.
 * 4. **El único `innerHTML` es el del servidor**: `html` y `prompt_html`
 *    vienen renderizados y escapados por `markdown.py`. Todo lo demás va con
 *    `textContent`.
 * 5. **La selección viaja en la dirección** (`?plataforma=&pregunta=&perfil=`)
 *    y se reescribe con `replaceState`: cambiar de pregunta no agrega una
 *    entrada al historial, así que Atrás vuelve a la ficha y no recorre cada
 *    pregunta leída.
 */

/* Los textos de la sección de entrada en la ficha, en un solo lugar. */
const TITULO_DE_LA_ENTRADA = "Lo que respondió la IA";
const BOTON_DE_LA_ENTRADA = "Leer las respuestas completas";
const BAJADA_DE_LA_ENTRADA = (nombre) => `Lee tal cual lo que respondió cada plataforma sobre ${nombre} y su rubro.`;

const SIN_MEDICION_EN_LA_PREGUNTA = "Sin medición en esta pregunta";
const SIN_RESPUESTA = "Esta plataforma no respondió esta pregunta en la medición.";
const ENLACE_SIN_RESPUESTA = "Ese enlace no lleva a ninguna respuesta del panel.";
const ENLACE_SIN_RESPUESTA_DETALLE = "Puede que el enlace esté incompleto o mal copiado. Desde la ficha de la marca se llega a todas las respuestas disponibles.";

/* El símbolo del sprite (`iconos.svg`) de cada plataforma. */
const ICONO_DE_PLATAFORMA = {
  chatgpt: "openai", google_ai_mode: "google", claude: "anthropic",
  gemini: "gemini", perplexity: "perplexity", copilot: "copilot",
};
const iconoDePlataforma = (id) => {
  const s = nodoSvg("svg", { viewBox: "0 0 16 16", width: 18, height: 18, "aria-hidden": "true", focusable: "false" }, "rsp-ico");
  s.append(svgEl("use", { href: aBase(`/static/iconos.svg#${ICONO_DE_PLATAFORMA[id] || "generico"}`) }));
  return s;
};

/** La sección de entrada al final de la zona pública de la ficha. */
function entradaARespuestas(nombre, bid, cat) {
  /* Por `navegar`, como un enlace: un error al cargar cae en su pantalla. */
  const b = boton("rsp-entrar", BOTON_DE_LA_ENTRADA, () => navegar({ vista: "respuestas", brand_id: bid, categoria: cat,
    plataforma: null, pregunta: null, perfil: null, vs: null, cartera: [] }));
  const s = seccion(null, TITULO_DE_LA_ENTRADA, BAJADA_DE_LA_ENTRADA(nombre), nodo("div", "rsp-entrada-acc", b));
  s.classList.add("rsp-entrada");
  return s;
}

/* ── La selección ──────────────────────────────────────────────────────── */

const preguntaDe = (cat, id) => (cat.preguntas || []).find((p) => p.id === id) || null;
const hayEn = (p, plataforma) => !!p && (p.plataformas || []).includes(plataforma);

/** La selección que se pinta, a partir de lo que pide la dirección.
 *
 *  Sin pregunta, la primera del catálogo. Sin plataforma, la primera que
 *  tiene respuestas en esa pregunta (o la primera del catálogo si ninguna).
 *  El perfil solo existe en las preguntas que lo tienen: en las demás se
 *  descarta, y en esas, sin perfil pedido, va el primero.
 *
 *  Devuelve `null` si la dirección nombra una pregunta, plataforma o perfil
 *  que el catálogo no tiene: eso es un enlace roto, no una selección. Una
 *  plataforma que existe pero no midió esa pregunta SÍ se respeta: se dice
 *  que no respondió en vez de mostrar otra cosa. */
function seleccionPedida(cat, pedida) {
  const pregs = cat.preguntas || [];
  const plats = (cat.plataformas || []).map((p) => p.id);
  if (!pregs.length || !plats.length) return null;
  const p = pedida.pregunta ? preguntaDe(cat, pedida.pregunta) : pregs[0];
  if (!p) return null;
  if (pedida.plataforma && !plats.includes(pedida.plataforma)) return null;
  const plataforma = pedida.plataforma || plats.find((x) => hayEn(p, x)) || plats[0];
  const perfiles = (p.perfiles || []).map((x) => x.id);
  let perfil = null;
  if (perfiles.length) {
    if (pedida.perfil && !perfiles.includes(pedida.perfil)) return null;
    perfil = pedida.perfil || perfiles[0];
  }
  return { plataforma, pregunta: p.id, perfil };
}

/** La plataforma a la que se pasa al seguir (`paso` 1) o volver (`paso` -1)
 *  desde `plataforma` sin salir de la pregunta: la siguiente, en el orden del
 *  catálogo, que tiene respuestas en ella. Salta las que no la midieron.
 *  `null` en los extremos (no hay más hacia ese lado). */
function plataformaVecina(cat, pregunta, plataforma, paso) {
  const p = preguntaDe(cat, pregunta);
  const ids = (cat.plataformas || []).map((x) => x.id);
  const i = ids.indexOf(plataforma);
  if (!p || i < 0 || (paso !== 1 && paso !== -1)) return null;
  for (let j = i + paso; j >= 0 && j < ids.length; j += paso) if (hayEn(p, ids[j])) return ids[j];
  return null;
}

/** Qué paso pide un deslizamiento del dedo: 1 (hacia la izquierda: seguir),
 *  -1 (hacia la derecha: volver) o 0 si no es un deslizamiento horizontal
 *  claro (poco recorrido, o más vertical que horizontal: es un scroll). */
function pasoDeDeslizar(dx, dy, umbral = 60) {
  if (Math.abs(dx) < umbral || Math.abs(dx) < 1.5 * Math.abs(dy)) return 0;
  return dx < 0 ? 1 : -1;
}

/** Elegir otra pregunta desde la pantalla. Si la plataforma elegida no la
 *  midió se pasa a la primera que sí: el botón elegido quedaría apagado. */
function alElegirPregunta(cat, sel, id) {
  const p = preguntaDe(cat, id);
  if (!p) return sel;
  const plats = (cat.plataformas || []).map((x) => x.id);
  const plataforma = hayEn(p, sel.plataforma) ? sel.plataforma : (plats.find((x) => hayEn(p, x)) || sel.plataforma);
  const perfiles = (p.perfiles || []).map((x) => x.id);
  const perfil = perfiles.length ? (perfiles.includes(sel.perfil) ? sel.perfil : perfiles[0]) : null;
  return { plataforma, pregunta: p.id, perfil };
}

/* ── La página ─────────────────────────────────────────────────────────── */

/* El estado de la página en pantalla. `raiz` permite saber si sigue siendo
 * la que se ve: Atrás y Adelante entre dos selecciones de la misma marca no
 * vuelven a pedir el catálogo. */
let RSP = null;
/* Cuál pedido de respuesta es el vigente: uno viejo que llega tarde no pinta. */
let RSP_PEDIDO = 0;

const urlDeRespuestas = (bid, extra) => {
  const q = new URLSearchParams();
  Object.entries(extra).forEach(([k, v]) => { if (v) q.set(k, v); });
  const s = q.toString();
  return `/api/marca/${encodeURIComponent(bid)}/respuestas${s ? `?${s}` : ""}`;
};

/** Fija la selección en `ruta` y en la barra, sin una entrada nueva. */
function fijarSeleccion(sel) {
  ruta = { ...ruta, vista: "respuestas", brand_id: RSP.bid, categoria: RSP.cat, ...sel };
  const h = rutaAHash(ruta);
  if (h !== location.hash) history.replaceState(null, "", h);
}

async function verRespuestas(bid, cat = null, pedida = {}) {
  const v = $("#vista");
  const mismo = RSP && RSP.bid === bid && RSP.cat === cat && v.contains(RSP.raiz);
  publicar({ vista: "respuestas", categoria: cat, brand_id: bid, plataforma: pedida.plataforma || null,
    pregunta: pedida.pregunta || null, perfil: pedida.perfil || null, vs: null, cartera: [] });
  if (!mismo) {
    RSP = null;
    RSP_PEDIDO += 1;
    v.replaceChildren(el("p", "cargando", "Cargando…"));
    const opciones = await pedir(urlDeRespuestas(bid, {}) + "/opciones" + (cat ? `?categoria=${encodeURIComponent(cat)}` : ""));
    RSP = { bid, cat, opciones, raiz: nodo("div", "rsp"), sel: null };
  }
  const sel = seleccionPedida(RSP.opciones, pedida);
  if (!sel) {
    RSP = null;
    return enlaceRoto(ENLACE_SIN_RESPUESTA, ENLACE_SIN_RESPUESTA_DETALLE);
  }
  if (!mismo) montarRespuestas(v);
  return elegir(sel);
}

function montarRespuestas(v) {
  const d = RSP.opciones;
  const cid = d.category_id || (d.categoria && d.categoria.id);
  const nombreCat = (d.categoria && d.categoria.nombre) || cid;
  migas([
    { t: "Rubros", ir: () => verGrilla(null) },
    ...(cid ? [{ t: nombreCat, ir: () => verCategoria(cid) }] : []),
    { t: d.nombre, ir: () => verMarca(RSP.bid, RSP.cat) },
    { t: "Respuestas" },
  ]);
  contarVista(caminoDeMarca(RSP.bid, "/respuestas"),
    [d.nombre, cid ? nombreCat : null, "Respuestas"].filter(Boolean).join(" · "), cid || null, RSP.bid);
  /* «Volver» de la cabecera: a la ficha de la marca, con su rubro si venía. */
  const bid = RSP.bid, cat = RSP.cat;
  volverDeCabecera({ nombre: d.nombre, ir: () => navegar({ vista: "marca", brand_id: bid, categoria: cat, vs: null, cartera: [] }) });
  const r = RSP.raiz;
  RSP.nodos = {
    plataformas: nodo("div", "rsp-plats", conAtributo(nodo("div", "rsp-rotulo", "Plataforma"), "id", "rsp-rot-plat")),
    pregunta: nodo("label", "rsp-campo", nodo("span", "rsp-rotulo", "Pregunta")),
    perfiles: nodo("div", "rsp-perfiles"),
    zona: nodo("div", "rsp-zona"),
    anuncio: nodo("div", "rsp-anuncio"),
  };
  RSP.nodos.anuncio.setAttribute("role", "status");
  RSP.nodos.plataformas.setAttribute("role", "group");
  RSP.nodos.plataformas.setAttribute("aria-labelledby", "rsp-rot-plat");
  RSP.nodos.plataformas.append(nodo("div", "rsp-plat-lista", d.plataformas.map((p) => {
    const b = boton("rsp-plat", null, () => elegir({ ...RSP.sel, plataforma: p.id }));
    b.dataset.plataforma = p.id;
    b.append(iconoDePlataforma(p.id), nodo("span", "rsp-plat-txt", nodo("span", "rsp-plat-nom", p.nombre || p.id),
      nodo("span", "rsp-plat-nota", SIN_MEDICION_EN_LA_PREGUNTA)));
    return b;
  })));
  const sel = nodo("select", "rsp-select");
  sel.id = "rsp-pregunta";
  const grupo = (rotulo, xs) => (xs.length ? conAtributo(nodo("optgroup", null, xs.map((p) => {
    const o = nodo("option", null, p.texto || p.nombre || p.id);
    o.value = p.id;
    return o;
  })), "label", rotulo) : null);
  const pub = d.preguntas.filter((p) => !p.privada);
  poner(sel, [
    grupo("Preguntas sobre el rubro", pub.filter((p) => p.nivel === "rubro")),
    grupo(`Preguntas sobre ${d.nombre}`, pub.filter((p) => p.nivel !== "rubro")),
    grupo("Zona privada", d.preguntas.filter((p) => p.privada)),
  ]);
  sel.onchange = () => elegir(alElegirPregunta(RSP.opciones, RSP.sel, sel.value));
  RSP.nodos.pregunta.append(sel);
  r.replaceChildren(
    nodo("div", "rsp-cab", nodo("h2", null, d.nombre),
      nodo("p", null, "Elige una plataforma y una pregunta para leer la respuesta completa, tal como la escribió.")),
    nodo("div", "rsp-sel", RSP.nodos.plataformas, RSP.nodos.pregunta, RSP.nodos.perfiles),
    RSP.nodos.zona, RSP.nodos.anuncio);
  v.replaceChildren(r);
}

/** Pinta los selectores con `sel` y pide la respuesta que nombra. */
async function elegir(sel, cambio = null) {
  RSP.sel = sel;
  RSP.ir = null;
  fijarSeleccion(sel);
  const p = preguntaDe(RSP.opciones, sel.pregunta);
  RSP.raiz.querySelectorAll(".rsp-plat").forEach((b) => {
    const sin = !hayEn(p, b.dataset.plataforma);
    b.disabled = sin;
    b.classList.toggle("sin", sin);
    b.setAttribute("aria-pressed", String(b.dataset.plataforma === sel.plataforma));
  });
  RSP.raiz.querySelector("#rsp-pregunta").value = sel.pregunta;
  const per = RSP.nodos.perfiles;
  per.replaceChildren();
  per.hidden = !(p.perfiles && p.perfiles.length);
  if (!per.hidden) {
    per.setAttribute("role", "group");
    per.setAttribute("aria-label", "Perfil");
    per.append(nodo("div", "rsp-rotulo", "Perfil"), nodo("div", "rsp-perfil-lista", p.perfiles.map((x) => {
      const b = boton("rsp-perfil", x.nombre || x.id, () => elegir({ ...RSP.sel, perfil: x.id }));
      b.dataset.perfil = x.id;
      b.setAttribute("aria-pressed", String(x.id === sel.perfil));
      return b;
    })));
  }
  const zona = RSP.nodos.zona;
  const mio = ++RSP_PEDIDO;
  /* No `cargando`: esa clase hace que la precarga tape la pantalla entera, y
   * aquí solo cambia la tarjeta; los selectores siguen a la vista. */
  zona.replaceChildren(el("p", "rsp-cargando", "Cargando la respuesta…"));
  let d;
  try {
    d = await pedir(urlDeRespuestas(RSP.bid, {
      plataforma: sel.plataforma, pregunta: sel.pregunta, perfil: sel.perfil, categoria: RSP.cat }));
  } catch (e) {
    if (mio !== RSP_PEDIDO) return;
    if (e && e.codigo === "not_found") {
      RSP = null;
      return enlaceRoto(ENLACE_SIN_RESPUESTA, ENLACE_SIN_RESPUESTA_DETALLE);
    }
    zona.replaceChildren(nodo("p", "rsp-error", "No se pudo cargar la respuesta: el servidor no contestó. Intenta de nuevo en unos minutos."));
    return;
  }
  if (mio !== RSP_PEDIDO) return;
  pintarRespuestas(zona, d, cambio);
}

const FECHA = (iso) => {
  const f = new Date(iso);
  return Number.isNaN(f.getTime()) ? null
    : f.toLocaleDateString(FORMATO, { day: "numeric", month: "long", year: "numeric", timeZone: "America/Santiago" });
};

/** La leyenda de los colores de la mención: una por página, arriba de las
 *  respuestas. La manda el servidor solo en las preguntas con polaridad;
 *  aquí solo se pinta.
 *
 *  Cada etiqueta es un botón con un ícono de información: al presionarlo
 *  (dedo, clic o teclado) abre un globo con la definición; con mouse también
 *  al pasar encima. Hay un solo globo por leyenda, así que nunca hay dos
 *  abiertos; se cierra con Escape, con un toque fuera o al abrir otro. */
const ICONO_INFO = () => {
  const s = nodoSvg("svg", { viewBox: "0 0 16 16", width: 12, height: 12, "aria-hidden": "true", focusable: "false" }, "rsp-ley-i");
  s.append(svgEl("circle", { cx: 8, cy: 8, r: 6.6, fill: "none", stroke: "currentColor", "stroke-width": 1.5 }),
    svgEl("circle", { cx: 8, cy: 4.9, r: 1.05, fill: "currentColor" }),
    svgEl("path", { d: "M8 7.3v4.4", stroke: "currentColor", "stroke-width": 1.7, "stroke-linecap": "round" }));
  return s;
};
let LEY_ABIERTA = null;   // { boton, tip, porMouse }
let LEY_N = 0;
function cerrarLeyenda() {
  const a = LEY_ABIERTA;
  if (!a) return;
  LEY_ABIERTA = null;
  a.tip.hidden = true;
  a.boton.setAttribute("aria-expanded", "false");
  a.boton.removeAttribute("aria-describedby");
}
function abrirLeyenda(caja, tip, boton, texto, porMouse = false) {
  cerrarLeyenda();
  tip.textContent = texto;
  tip.hidden = false;
  boton.setAttribute("aria-expanded", "true");
  boton.setAttribute("aria-describedby", tip.id);
  /* Debajo de la etiqueta, sin salirse de la ventana (la del extremo
   * derecho lo empuja hacia la izquierda). */
  const c = caja.getBoundingClientRect(), b = boton.getBoundingClientRect();
  const margen = 8, ancho = tip.offsetWidth;
  const izq = acotar(b.left, margen, Math.max(margen, window.innerWidth - ancho - margen));
  tip.style.left = `${izq - c.left}px`;
  tip.style.top = `${b.bottom - c.top + 6}px`;
  LEY_ABIERTA = { boton, tip, porMouse };
}
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && LEY_ABIERTA) { e.preventDefault(); cerrarLeyenda(); }
});
document.addEventListener("pointerdown", (e) => {
  if (LEY_ABIERTA && !LEY_ABIERTA.boton.contains(e.target) && !LEY_ABIERTA.tip.contains(e.target)) cerrarLeyenda();
});

function leyendaDeColores(ley) {
  if (!ley || !Array.isArray(ley.items) || !ley.items.length) return null;
  const tip = nodo("div", "rsp-ley-tip");
  tip.id = `rsp-ley-tip-${++LEY_N}`;
  tip.setAttribute("role", "tooltip");
  tip.hidden = true;
  const caja = nodo("div", "rsp-leyenda", nodo("span", "rsp-ley-tit", ley.titulo || ""),
    nodo("ul", "rsp-ley-lista", ley.items.map((i) => {
      const b = nodo("button", `rsp-ley-muestra mencion-${i.id}`, nodo("span", null, i.nombre), ICONO_INFO());
      b.type = "button";
      b.setAttribute("aria-expanded", "false");
      b.setAttribute("aria-controls", tip.id);
      const texto = i.descripcion || "";
      b.addEventListener("click", () => {
        const mia = LEY_ABIERTA && LEY_ABIERTA.boton === b;
        if (mia && !LEY_ABIERTA.porMouse) cerrarLeyenda();
        else abrirLeyenda(caja, tip, b, texto);
      });
      b.addEventListener("pointerenter", (e) => {
        if (e.pointerType === "mouse" && !(LEY_ABIERTA && LEY_ABIERTA.boton === b)) abrirLeyenda(caja, tip, b, texto, true);
      });
      b.addEventListener("pointerleave", (e) => {
        if (e.pointerType === "mouse" && LEY_ABIERTA && LEY_ABIERTA.boton === b && LEY_ABIERTA.porMouse) cerrarLeyenda();
      });
      return nodo("li", "rsp-ley-item", b);
    })), tip);
  caja.setAttribute("role", "note");
  return caja;
}

function tarjetaDeRespuesta(d, r) {
  const t = nodo("article", "rsp-tarjeta");
  const pregunta = nodo("p", "rsp-pregunta");
  /* La pregunta tal como se hizo: la renderiza el servidor (regla 4). */
  if (r.prompt_html) pregunta.innerHTML = r.prompt_html;
  else pregunta.textContent = (d.pregunta && d.pregunta.texto) || "";
  const perfil = d.pregunta && d.pregunta.perfil ? d.pregunta.perfil.nombre : null;
  const fecha = r.captured_at ? FECHA(r.captured_at) : null;
  poner(t, [
    nodo("div", "rsp-meta", nodo("span", "rsp-meta-plat", iconoDePlataforma(d.plataforma), nodo("b", null, d.plataforma_nombre || d.plataforma)),
      fecha ? nodo("span", null, fecha) : null, perfil ? nodo("span", null, `Perfil ${perfil.toLowerCase()}`) : null),
    pregunta,
    r.aparece === false ? nodo("p", "rsp-aviso", `Esta respuesta no nombra a ${d.nombre}`) : null]);
  const txt = nodo("div", "rsp-texto");
  txt.innerHTML = r.html;
  txt.querySelectorAll("figure.aim-lugar-foto[data-lugar]").forEach(observarFotoDeLugar);
  t.append(txt);
  return t;
}

/* ── Fotos de las fichas de lugar (Google AI Mode) ─────────────────────────
 * El servidor deja el hueco de 120×120 (`figure.aim-lugar-foto`) solo si el
 * lugar puede tener foto y el gasto del mes lo permite. Cada foto se le
 * cobra al proyecto, así que se pide cuando la ficha se acerca a la
 * pantalla, una vez por lugar mientras la página está abierta (el mismo
 * lugar aparece en varias corridas). La imagen viene directo de Google; el
 * autor y el enlace a Google Maps van debajo, como piden sus términos. Si
 * no hay foto, el hueco se quita y la ficha queda como siempre. Todo va con
 * nodos: nada de lo que llega se interpreta como HTML. */
const TEXTO_FOTO_DE = "Foto: ";
const FOTOS_DE_LUGAR = new Map();
const VIGIA_DE_FOTOS = typeof IntersectionObserver === "function"
  ? new IntersectionObserver((entradas) => entradas.forEach((e) => {
    if (!e.isIntersecting) return;
    VIGIA_DE_FOTOS.unobserve(e.target);
    ponerFotoDeLugar(e.target);
  }), { rootMargin: "200px" })
  : null;

function observarFotoDeLugar(fig) {
  if (VIGIA_DE_FOTOS) VIGIA_DE_FOTOS.observe(fig);
  else ponerFotoDeLugar(fig);
}

function fotoDeLugar(cid) {
  if (!FOTOS_DE_LUGAR.has(cid)) {
    FOTOS_DE_LUGAR.set(cid, pedir(`/api/foto-lugar/${encodeURIComponent(cid)}`)
      .then((d) => (d && d.foto && typeof d.foto.url === "string" && d.foto.url.startsWith("https://")) ? d.foto : null)
      .catch(() => null));
  }
  return FOTOS_DE_LUGAR.get(cid);
}

function quitarFotoDeLugar(fig) {
  const ficha = fig.closest(".aim-lugar");
  if (ficha) ficha.classList.remove("aim-lugar-con-foto");
  fig.remove();
}

function enlaceExterno(texto, url) {
  if (typeof url !== "string" || !url.startsWith("https://")) return nodo("span", null, texto);
  const a = nodo("a", null, texto);
  a.href = url;
  a.target = "_blank";
  a.rel = "noopener noreferrer";
  return a;
}

async function ponerFotoDeLugar(fig) {
  const foto = await fotoDeLugar(fig.dataset.lugar);
  if (!fig.isConnected) return;
  if (!foto) { quitarFotoDeLugar(fig); return; }
  const img = document.createElement("img");
  img.alt = "";
  img.loading = "lazy";
  img.decoding = "async";
  img.referrerPolicy = "no-referrer";
  img.width = 120;
  img.height = 120;
  img.addEventListener("error", () => quitarFotoDeLugar(fig), { once: true });
  img.src = foto.url;
  const caja = fig.querySelector(".aim-foto-caja");
  (caja || fig).append(img);
  const pie = fig.querySelector(".aim-foto-autor");
  if (pie) {
    const autores = (foto.autores || []).filter((a) => a && a.nombre);
    const partes = [];
    autores.forEach((a, i) => { if (i) partes.push(", "); partes.push(enlaceExterno(a.nombre, a.uri)); });
    poner(pie, [autores.length ? TEXTO_FOTO_DE : null, partes, autores.length ? " · " : null,
      enlaceExterno("Google Maps", foto.maps_uri)]);
  }
}

/** Las respuestas de la selección. Con más de una corrida, se deslizan de
 *  lado: en el teléfono con el dedo (scroll-snap), en el escritorio con las
 *  flechas ‹ › o con ← → del teclado. Pasado el último extremo de una
 *  plataforma se sigue con la primera respuesta de la siguiente (y al revés):
 *  `cambio` dice por dónde se entra (`entra`) y qué recibe el foco (`foco`). */
function pintarRespuestas(zona, d, cambio = null) {
  RSP.ir = null;
  const rs = [...(d.respuestas || [])].sort((a, b) => (a.corrida || 0) - (b.corrida || 0));
  if (!rs.length) {
    zona.replaceChildren(nodo("p", "rsp-vacio", SIN_RESPUESTA));
    return;
  }
  const sel = RSP.sel;
  const hayVecina = (paso) => !!plataformaVecina(RSP.opciones, sel.pregunta, sel.plataforma, paso);
  const pista = nodo("div", "rsp-pista", rs.map((r) => tarjetaDeRespuesta(d, r)));
  const leyenda = leyendaDeColores(d.pregunta && d.pregunta.leyenda);
  if (rs.length < 2 && !hayVecina(-1) && !hayVecina(1)) {
    zona.replaceChildren(pista);
    if (leyenda) zona.prepend(leyenda);
    return;
  }
  pista.tabIndex = 0;
  pista.setAttribute("aria-label", "Respuestas de esta pregunta");
  const cuenta = nodo("span", "rsp-cuenta");
  cuenta.setAttribute("aria-live", "polite");
  const ant = boton("rsp-flecha rsp-ant", "‹", () => ir(actual - 1, "ant"));
  const sig = boton("rsp-flecha rsp-sig", "›", () => ir(actual + 1, "sig"));
  ant.setAttribute("aria-label", "Respuesta anterior");
  sig.setAttribute("aria-label", "Respuesta siguiente");
  let actual = 0;
  /* N es `total_corridas` del servidor: las respuestas que devolvió. */
  const total = rs[0].total_corridas || rs.length;
  const marcar = (i) => {
    actual = acotar(i, 0, rs.length - 1);
    cuenta.textContent = `Respuesta ${actual + 1} de ${total}`;
    ant.disabled = actual === 0 && !hayVecina(-1);
    sig.disabled = actual === rs.length - 1 && !hayVecina(1);
  };
  const ir = (i, foco = "pista") => {
    if (i < 0 || i > rs.length - 1) {
      const v = plataformaVecina(RSP.opciones, sel.pregunta, sel.plataforma, i < 0 ? -1 : 1);
      if (v) elegir({ ...sel, plataforma: v }, { entra: i < 0 ? "ultima" : "primera", foco });
      return;
    }
    marcar(i);
    const quieto = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    pista.scrollTo({ left: actual * pista.clientWidth, behavior: quieto ? "auto" : "smooth" });
  };
  let cuadro = 0;
  pista.addEventListener("scroll", () => {
    if (cuadro) return;
    cuadro = requestAnimationFrame(() => {
      cuadro = 0;
      if (pista.clientWidth) marcar(Math.round(pista.scrollLeft / pista.clientWidth));
    });
  });
  /* El deslizamiento del dedo dentro de la plataforma lo hace el scroll-snap.
   * Aquí solo se atiende el que no mueve nada porque ya se está en un extremo
   * (primera o última corrida): ese cruza de plataforma. Un gesto que empieza
   * sobre algo con scroll horizontal propio (una tabla, un bloque de código)
   * es de ese bloque, y uno más vertical que horizontal es un scroll. */
  let toque = null;
  const conScrollLateral = (n) => {
    for (; n && n !== pista; n = n.parentElement) {
      if (n.scrollWidth > n.clientWidth + 1 && /auto|scroll/.test(getComputedStyle(n).overflowX)) return true;
    }
    return false;
  };
  pista.addEventListener("touchstart", (e) => {
    const c = e.touches[0];
    toque = e.touches.length === 1 && !conScrollLateral(e.target)
      ? { x: c.clientX, y: c.clientY, izq: pista.scrollLeft, i: actual } : null;
  }, { passive: true });
  pista.addEventListener("touchcancel", () => { toque = null; }, { passive: true });
  pista.addEventListener("touchend", (e) => {
    const t0 = toque;
    toque = null;
    const c = e.changedTouches[0];
    if (!t0 || !c || Math.abs(pista.scrollLeft - t0.izq) > 2) return;
    const paso = pasoDeDeslizar(c.clientX - t0.x, c.clientY - t0.y);
    if ((paso === 1 && t0.i === rs.length - 1) || (paso === -1 && t0.i === 0)) ir(t0.i + paso);
  }, { passive: true });
  RSP.ir = (paso) => ir(actual + paso);
  const inicio = cambio && cambio.entra === "ultima" ? rs.length - 1 : 0;
  marcar(inicio);
  zona.replaceChildren(pista);
  zona.prepend(nodo("div", "rsp-nav", cuenta, nodo("span", "rsp-flechas", ant, sig)));
  if (leyenda) zona.prepend(leyenda);
  if (inicio) pista.scrollLeft = inicio * pista.clientWidth;
  if (cambio) {
    /* El cambio de plataforma se anuncia y el foco queda donde estaba el
     * gesto: la flecha usada, o la pista si esa ya no puede avanzar. */
    RSP.nodos.anuncio.textContent = `${d.plataforma_nombre || d.plataforma}. ${cuenta.textContent}`;
    const f = { ant, sig }[cambio.foco];
    (f && !f.disabled ? f : pista).focus({ preventScroll: true });
  }
}

/* ← → cambian de corrida (y, en los extremos, de plataforma) mientras la página está en pantalla, salvo cuando
 * el foco está en un control que ya usa esas teclas. */
document.addEventListener("keydown", (e) => {
  if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
  if (e.altKey || e.ctrlKey || e.metaKey || e.shiftKey) return;
  if (!RSP || !RSP.ir || !document.contains(RSP.raiz) || !RSP.raiz.querySelector(".rsp-nav")) return;
  const t = e.target;
  if (t && t.closest && t.closest("select, input, textarea, [contenteditable]")) return;
  e.preventDefault();
  RSP.ir(e.key === "ArrowLeft" ? -1 : 1);
});
