/* Panel de producto de Según la IA — rankings, fichas y drill-down.
 *
 * Reglas de este front, todas con su razón:
 *
 * 1. **El rótulo de «1 de 5 dimensiones» lo escribe el servidor**, derivado
 *    de `dimension` y `dimensiones_del_indice` de las filas mostradas. Acá
 *    no hay ningún string con ese texto: si el dato cambiara, el rótulo lo
 *    sigue solo.
 * 2. **Nada de evolución.** No hay flecha, delta ni «subió N puestos» en
 *    ninguna función de este archivo, porque el puesto no sirve para
 *    comparar dos mediciones: entre dos configuraciones, 105 de 427 marcas
 *    cambian de puesto moviéndose MENOS que el umbral de su categoría.
 * 3. **`presencia` se dibuja con pastillas**, una por respuesta de la celda
 *    y no con una barra: solo puede tomar unos pocos valores. Cuántas son
 *    sale del dato —hoy 3 por superficie, antes 6—, nunca de este archivo.
 * 4. **El único `innerHTML` con contenido del servidor** es el del texto de
 *    las respuestas, que viene renderizado y escapado por `markdown.py`.
 *    Todo lo demás se escribe con `textContent`: los nombres de marca
 *    vienen del YAML del universo y no se confían a ciegas.
 * 5. **Lo que explica una cifra NO se escribe acá.** La regla, que vale
 *    para los dos archivos y está escrita entera en `vistas.py`:
 *
 *      Si la frase contiene una cifra del dato —o diría otra cosa si el
 *      dato cambiara— la escribe el SERVIDOR, derivada de esa cifra. Si
 *      solo nombra una parte de la pantalla (un encabezado, un botón, el
 *      rótulo de un campo) la escribe el FRONT.
 *
 *    Es la misma razón del rótulo y del encabezado de corrida: una frase a
 *    mano al lado de un número envejece en silencio. Las etiquetas
 *    derivadas llegan en dos tamaños —`texto` para una pastilla, `detalle`
 *    para la frase entera— y acá se elige cuál entra, nunca cómo se dice.
 *
 *    **La excepción, declarada:** las frases que cuentan lo que quedó EN
 *    PANTALLA —hoy solo la bajada del drill-down— siguen acá, porque su
 *    insumo no es una fila sino el conjunto mostrado, que el servidor no
 *    conoce.
 * 6. **La cara de una tarjeta de categoría NO lleva puntaje crudo.** La
 *    pantalla inicial era un ranking unificado de las 427 marcas y traía un
 *    aviso que desactivaba la comparación que esa pantalla invitaba a hacer:
 *    el puntaje crudo está confundido con el tamaño de la categoría. La
 *    grilla elimina la pantalla; poner 55 puntajes crudos en las tarjetas
 *    reintroduciría el problema intacto. Lo que va en la cara es el nombre
 *    de la categoría, cuántas marcas tiene y su podio.
 * 7. **Ningún identificador técnico se dibuja donde va un nombre.** Ni
 *    `google_ai_mode` ni `combustibles-gas`: los nombres legibles los
 *    resuelve `vocabulario.py` en el servidor, en un solo sitio, y viajan
 *    en el payload al lado del identificador —que no se va, porque es lo
 *    que la URL nombra—. Si una plataforma llegara sin nombre declarado,
 *    lo que se dibuja es su identificador y no un hueco.
 */

const $ = (s) => document.querySelector(s);

/* ── Prefijo y modo interno ──────────────────────────────────────────────
 *
 * El mismo panel se sirve en el sitio público (en la raíz) y en la entrada
 * interna, bajo el prefijo de una medición (`/m/2026-11`). El servidor
 * lo deja en `window.PANEL_BASE` y `window.PANEL_INTERNO`; sin ellos, el
 * panel es el de siempre.
 *
 * **Toda petición sale por `pedirCrudo`**, que antepone el prefijo. Es el
 * ÚNICO `fetch` del front (un test lo exige): una petición escrita a mano
 * con la ruta de la raíz llegaría a otro servicio y no a este panel. Lo mismo
 * vale para las direcciones de imágenes y figuras: pasan por `aBase`. */
const BASE = typeof window !== "undefined" && typeof window.PANEL_BASE === "string" ? window.PANEL_BASE : "";
const MODO_INTERNO = typeof window !== "undefined" && window.PANEL_INTERNO === true;

/** Una dirección de la raíz del panel, con el prefijo puesto. Lo de otro
 *  sitio, lo relativo y lo que ya trae el prefijo queda igual. */
function aBase(ruta) {
  if (!BASE || typeof ruta !== "string" || !ruta.startsWith("/") || ruta.startsWith("//")) return ruta;
  if (ruta === BASE || ruta.startsWith(`${BASE}/`) || ruta.startsWith(`${BASE}?`)) return ruta;
  return BASE + ruta;
}

/** `/rubro/<id>` es la dirección que se comparte de un rubro: el servidor la
 *  sirve con la vista previa del rubro (`og_rubro.py`). Al llegar, la barra
 *  pasa a la dirección de siempre del panel con ese rubro en el fragmento
 *  (`/panel#/categoria/<id>`), sin crear una entrada de historial: desde ahí
 *  la navegación es la de siempre. Si ya trae fragmento, se conserva. Corre
 *  al cargar el archivo, antes de que nadie lea `location.hash`. */
function rubroDeLaDireccion() {
  if (typeof location === "undefined" || typeof history === "undefined" ||
      typeof location.pathname !== "string" || typeof history.replaceState !== "function") return;
  if (!location.pathname.startsWith(BASE)) return;
  const m = /^\/rubro\/([^/]+)\/?$/.exec(location.pathname.slice(BASE.length));
  if (!m) return;
  const hash = location.hash && location.hash !== "#" ? location.hash : `#/categoria/${m[1]}`;
  history.replaceState(null, "", `${BASE}/panel${hash}`);
}
rubroDeLaDireccion();

/** La única salida a la red. `raiz: true` es para lo que es de la entrada interna
 *  (su identidad, `/yo`) y vive fuera del prefijo a propósito. */
function pedirCrudo(ruta, opciones, { raiz = false } = {}) {
  return fetch(raiz ? ruta : aBase(ruta), opciones);
}

let TOKEN = null;
/* La configuración web de Firebase, tal como la entrega `/auth/config`.
 * Pública por diseño: viaja en el bundle de cualquier app web de Firebase. */
let FIREBASE = null;
let AUTH = null;
/* Lo dice el servidor en `/auth/config`, no una bandera del navegador: en
 * modo local el verificador acepta cualquier token y no hay credencial de
 * Firebase que pedir. Sin esto `arrancar` se queda esperando para siempre un
 * login que nadie va a completar. */
let AUTH_DESACTIVADA = false;
/* Host público (`/auth/config` → `publico`): el panel se lee sin sesión. No
 * se monta el login, no se manda Authorization y no hay «Salir» ni «Opinar»
 * (enviar exige sesión). Lo decide el servidor; por defecto, `false`. */
let MODO_PUBLICO = false;
/* ¿Puede el panel mostrar respuestas completas? Lo dice el servidor en
 * `/auth/config` (`con_respuestas`). Solo un `false` explícito las oculta
 * —el panel levantado desde un paquete de datos no las trae—: si el campo no
 * viene, todo funciona como siempre. */
let CON_RESPUESTAS = true;
const respuestasCompletasVisibles = () => CON_RESPUESTAS;
function aplicarConfigDeRespuestas(cfg) {
  CON_RESPUESTAS = !(cfg && cfg.con_respuestas === false);
}
/* La vía silenciosa —sesión de Firebase ya viva— se usa UNA vez por carga.
 * Si el servidor rechazara el token siempre, reusarla daría un bucle mudo
 * entre el 401 y el gate; a la segunda se muestra el botón. */
let SESION_SILENCIOSA_USADA = false;
/* Las 55 tarjetas, pedidas UNA vez por carga. La grilla es la pantalla
 * inicial y también el fondo de `#/categoria/…` —dar vuelta una tarjeta es
 * un cambio de dirección, no de datos—, así que volver a pedirlas en cada
 * vuelta sería pagar 55 categorías por una animación. */
let GRILLA = null;

let ruta = {
  vista: "grilla", categoria: null, brand_id: null, plataforma: null, vs: null, cartera: [],
};

/* ── La URL ─────────────────────────────────────────────────────────────
 *
 * El panel tenía cuatro vistas y ninguna dirección: no se podía mandar
 * «mira lo de Falabella», recargar volvía al ranking y Atrás se salía del
 * panel. Lo que faltaba no era el estado —`ruta` ya existía y ya se
 * mantenía al día— sino PUBLICARLO.
 *
 * **Fragmento (`#/…`) y no `pushState`, a conciencia.** Las dos formas
 * resuelven el problema. La diferencia está en lo que cuesta cada una:
 *
 * 1. Con `pushState` el enlace pegado llega al SERVIDOR, así que
 *    `/marca/falabella` tiene que devolver la cáscara o da 404. Eso son
 *    rutas nuevas en `app.py`, y la gramática de URLs pasaría a vivir en
 *    DOS archivos que pueden divergir sin que nada se ponga rojo: la
 *    quinta vista que alguien agregue andaría al navegar y daría 404
 *    pegada, que es el defecto de hoy disfrazado. Con fragmento la
 *    gramática vive en un solo archivo, este, y no hay un segundo lugar
 *    que pueda quedarse atrás.
 * 2. Ese trabajo en el servidor es exactamente la clase de cambio que ya
 *    costó caro acá: en la POC 1.1 el hueco no fue «la app no tenía auth»
 *    sino «esa ruta no pasaba por la auth que la app sí tenía». Toda ruta
 *    profunda que haya que agregar es una ruta más que puede quedar mal
 *    puesta. Con fragmento no se agrega ninguna, y `/`, `/static/*` y
 *    `/api/*` siguen siendo todo lo que el servidor sabe contestar.
 * 3. El fragmento NO viaja al servidor. El identificador de la marca que
 *    alguien está mirando no queda en el log de acceso del servidor ni en
 *    el de ningún proxy intermedio. En un panel cuyos identificadores son
 *    nombres de clientes reales, eso no es un detalle de estilo.
 *
 * Lo que se paga es una URL más fea —`…/#/marca/falabella`— y renunciar a
 * cualquier render del lado del servidor, que este front estático y sin
 * build no hacía igual.
 *
 * **Un solo traductor en cada sentido.** `rutaAHash` es el único sitio que
 * convierte estado en URL; `hashARuta`, el único que convierte URL en
 * estado; `irAlHash`, el único que LEE la barra. Y las vistas no publican
 * como un paso aparte: `publicar` es la misma llamada con la que ya
 * fijaban `ruta`, para que no exista la forma de fijar la ruta y olvidarse
 * de publicarla.
 */

/** `ruta` → el fragmento que la nombra.
 *
 *  La pantalla inicial se llama `#/categorias` y no `#/ranking`: lo que se
 *  muestra es una tarjeta por categoría, y `ranking` nombraba la lista
 *  unificada de las 427 marcas que esta grilla reemplazó. Una dirección que
 *  nombra una pantalla que ya no existe es peor que fea: manda a buscar
 *  otra cosa.
 *
 *  Las direcciones VIEJAS no se escriben nunca más, pero siguen llegando a
 *  algún lado correcto. Quien las traduce es `hashARuta`, que es el único
 *  sentido en el que hace falta: `#/ranking?categoria=X` describe lo mismo
 *  que `#/categoria/X` —una categoría sola— y ahí se normaliza.
 */
function rutaAHash(r) {
  const q = encodeURIComponent;
  if (r.vista === "categoria" && r.categoria) {
    return `#/categoria/${q(r.categoria)}`;
  }
  /* Una marca en varias categorías lleva la categoría en la dirección:
   * sin ella, el enlace pegado abriría la que el servidor elija por defecto
   * y no la que se estaba mirando. Las marcas de una sola categoría no la
   * llevan, y su dirección es la de siempre. */
  const cat = r.categoria ? `?categoria=${q(r.categoria)}` : "";
  if (r.vista === "celda" && r.brand_id && r.plataforma) {
    return `#/marca/${q(r.brand_id)}/superficie/${q(r.plataforma)}${cat}`;
  }
  /* Las respuestas de una marca: la selección (plataforma, pregunta y
   * perfil) viaja en la consulta para que el enlace se pueda compartir. La
   * corrida que se está leyendo no viaja: las tres llegan juntas. */
  if (r.vista === "respuestas" && r.brand_id) {
    const sel = [["plataforma", r.plataforma], ["pregunta", r.pregunta], ["perfil", r.perfil]]
      .filter(([, v]) => v).map(([k, v]) => `${k}=${q(v)}`);
    const consulta = [cat.slice(1), ...sel].filter(Boolean).join("&");
    return `#/marca/${q(r.brand_id)}/respuestas${consulta ? `?${consulta}` : ""}`;
  }
  if (r.vista === "marca" && r.brand_id) {
    /* La comparación viaja en la dirección para poder compartirla: `vs` es
     * la marca comparada y `cartera`, las demás marcas de la cartera,
     * separadas por comas. Sin `vs` no hay cartera: la cartera se arma
     * encima de la comparación. */
    const extra = [];
    if (r.vs) {
      extra.push(`vs=${q(r.vs)}`);
      if (r.cartera && r.cartera.length) extra.push(`cartera=${r.cartera.map(q).join(",")}`);
    }
    const consulta = [cat.slice(1), ...extra].filter(Boolean).join("&");
    return `#/marca/${q(r.brand_id)}${consulta ? `?${consulta}` : ""}`;
  }
  return "#/categorias";
}

/** El fragmento → la `ruta` que nombra, o `null` si no nombra ninguna.
 *
 *  `null` es «este enlace no apunta a ninguna vista del panel», que NO es
 *  lo mismo que «apunta a una marca que no existe». Lo segundo lo contesta
 *  la API con `not_found` y se muestra con el nombre de lo que faltó;
 *  mezclar los dos dejaría al lector sin saber si se equivocó de enlace o
 *  si borraron la marca.
 */
function hashARuta(h) {
  let partes, consulta;
  try {
    const crudo = String(h || "").replace(/^#/, "").replace(/^\//, "");
    const corte = crudo.indexOf("?");
    const camino = corte < 0 ? crudo : crudo.slice(0, corte);
    consulta = new URLSearchParams(corte < 0 ? "" : crudo.slice(corte + 1));
    partes = camino.split("/").filter(Boolean).map(decodeURIComponent);
  } catch {
    /* `decodeURIComponent` revienta con un `%` suelto. Un fragmento que el
     * navegador no puede ni deletrear es un enlace roto, no una vista. */
    return null;
  }
  const base = {
    vista: "grilla", categoria: null, brand_id: null, plataforma: null, vs: null, cartera: [],
  };
  /* `ranking` es la dirección VIEJA y se sigue entendiendo. No es cortesía:
   * esas URLs están pegadas en conversaciones, y un enlace que hoy llevaba
   * a algo y mañana dice «enlace no encontrado» se lee como que el panel se
   * rompió. Se traduce a lo que describe y la barra se reescribe sola:
   *
   *   `#/ranking`                → `#/categorias` (la grilla)
   *   `#/ranking?categoria=X`    → `#/categoria/X` (esa tarjeta, dada vuelta)
   *   `#/ranking?orden=…`        → el orden se DESCARTA: las dos pestañas se
   *                                fueron con el ranking unificado, y dentro
   *                                de una categoría el percentil es monótono
   *                                en el puntaje, así que nunca podía
   *                                cambiar el orden de nada.
   */
  if (partes.length === 0 ||
      (partes.length === 1 && (partes[0] === "categorias" || partes[0] === "ranking"))) {
    const cat = partes[0] === "ranking" ? (consulta.get("categoria") || null) : null;
    if (cat) return { ...base, vista: "categoria", categoria: cat };
    return { ...base };
  }
  if (partes.length === 2 && partes[0] === "categoria") {
    return { ...base, vista: "categoria", categoria: partes[1] };
  }
  if (partes.length === 2 && partes[0] === "marca") {
    return { ...base, vista: "marca", brand_id: partes[1],
             categoria: consulta.get("categoria") || null,
             vs: consulta.get("vs") || null,
             cartera: [...new Set((consulta.get("cartera") || "").split(",").map((x) => x.trim()).filter(Boolean))] };
  }
  /* Sin respuestas completas esas pantallas no existen: la dirección lleva a
   * la ficha de la marca (la dirección canónica se corrige sola). */
  if (!CON_RESPUESTAS && partes.length >= 3 && partes[0] === "marca" &&
      (partes[2] === "respuestas" || (partes.length === 4 && partes[2] === "superficie"))) {
    return { ...base, vista: "marca", brand_id: partes[1],
             categoria: consulta.get("categoria") || null, vs: null, cartera: [] };
  }
  if (partes.length === 3 && partes[0] === "marca" && partes[2] === "respuestas") {
    return { ...base, vista: "respuestas", brand_id: partes[1],
             categoria: consulta.get("categoria") || null,
             plataforma: consulta.get("plataforma") || null,
             pregunta: consulta.get("pregunta") || null,
             perfil: consulta.get("perfil") || null };
  }
  if (partes.length === 4 && partes[0] === "marca" && partes[2] === "superficie") {
    return { ...base, vista: "celda", brand_id: partes[1], plataforma: partes[3],
             categoria: consulta.get("categoria") || null };
  }
  return null;
}

/** Fija `ruta` Y la publica en la barra. Las cuatro vistas llaman a esto.
 *
 *  Escribir `location.hash` EMPUJA una entrada de historial: eso es lo que
 *  hace que Atrás retroceda un nivel en vez de salirse del panel.
 *
 *  Cuando el fragmento ya dice lo mismo no se escribe nada. Ese caso es el
 *  de la vista pedida por la propia URL —arranque, enlace pegado, Atrás y
 *  Adelante—: la entrada ya existe, y escribir otra la duplicaría, con lo
 *  que Atrás habría que apretarlo dos veces para moverse una.
 */
function publicar(r) {
  /* Cada vista nueva parte desde arriba. Cambiar de comparación dentro de la
   * misma ficha no es una vista nueva: la página se queda donde está. */
  const cambia = !ruta || ruta.vista !== r.vista || ruta.categoria !== r.categoria || ruta.brand_id !== r.brand_id;
  ruta = r;
  /* «Volver a todos los rubros» de la cabecera: en las vistas que ya tienen
   * su propio «volver» (la lista, el rubro y la ficha) sobra. */
  const vc = document.getElementById("volver-rubros");
  if (vc) vc.hidden = r.vista === "grilla" || r.vista === "categoria" || r.vista === "marca";
  /* Fuera de las respuestas, «Volver» lleva a los rubros (las respuestas lo ponen al montarse). */
  if (r.vista !== "respuestas") volverDeCabecera(null);
  if (cambia) alInicio();
  const h = rutaAHash(r);
  if (h !== location.hash) location.hash = h;
}

/* ── Pantallas para Google Analytics ─────────────────────────────────────
 *
 * Las direcciones del panel son fragmentos (`#/marca/…`), y Analytics no
 * mira el fragmento: sin esto, toda visita al panel cuenta como `/panel`.
 * Cada vista avisa su pantalla con `contarVista` una vez que tiene los
 * nombres (el del rubro y el de la marca llegan con los datos). Se envía
 * solo si la página carga un módulo que define `window.cookiesSegunLaia`
 * con la analítica aceptada; este repositorio no trae ninguno.
 *
 * El camino es una dirección legible SIN fragmento —`/panel/marca/<id>`—
 * porque Analytics lo descarta, y lleva solo identificadores públicos de
 * rubros y marcas. Una pantalla igual a la última contada no se cuenta
 * otra vez: cambiar la comparación o la pregunta no es otra pantalla, ni
 * lo es la normalización de la barra. */
let VISTA_CONTADA = null;

function contarVista(camino, titulo, rubro = null, marca = null) {
  if (camino === VISTA_CONTADA) return;
  const previa = VISTA_CONTADA;
  VISTA_CONTADA = camino;
  const c = window.cookiesSegunLaia;
  if (!c || typeof c.vista !== "function") return;
  const datos = { page_location: location.origin + camino, page_title: titulo };
  if (previa) datos.page_referrer = location.origin + previa;
  if (rubro) datos.rubro = rubro;
  if (marca) datos.marca = marca;
  try { c.vista(datos); } catch (e) { console.error("[analítica]", e); }
}

/** El camino de la pantalla de una marca, con lo que se agrega después. */
const caminoDeMarca = (bid, resto = "") => `/panel/marca/${encodeURIComponent(bid)}${resto}`;

/** «Volver» de la cabecera. Sin destino, lleva a todos los rubros («Volver» a
 *  secas en pantallas angostas); con destino `{nombre, ir}` dice adónde lleva
 *  («Volver a Copec») y lo lleva ahí: es el caso de las respuestas de una
 *  marca, que vuelven a su ficha. */
let VOLVER_DE_CABECERA = null;
function volverDeCabecera(destino) {
  const b = document.getElementById("volver-rubros");
  VOLVER_DE_CABECERA = destino || null;
  if (!b || typeof b.replaceChildren !== "function") return;
  const flecha = el("span", "cg-ver-flecha", "←");
  flecha.setAttribute("aria-hidden", "true");
  if (destino) {
    const quien = el("span", "sia-volver-marca", destino.nombre);
    /* Hasta la tableta se ve solo «← Copec» (el `title` y el lector de pantalla dicen «Volver a Copec»). */
    const txt = el("span");
    txt.append(el("span", "sia-volver-largo", "Volver a "), quien);
    b.replaceChildren(flecha, txt);
    b.title = `Volver a ${destino.nombre}`;
    b.setAttribute("aria-label", b.title);
  } else {
    const txt = el("span", null, "Volver");
    txt.append(el("span", "sia-volver-largo", " a todos los rubros"));
    b.replaceChildren(flecha, txt);
    b.title = "";
    b.removeAttribute("aria-label");
  }
}

/** La pantalla de «ese enlace no lleva a donde dice».
 *
 *  Nunca queda en blanco y nunca deja puesto lo de la vista anterior: el
 *  rótulo y las migas se limpian acá. Un enlace a una marca borrada que
 *  dejara el rótulo y las migas de la marca que se estaba mirando sería la
 *  peor de las dos fallas: no romper, pero mostrar otra cosa.
 */
function enlaceRoto(titulo, detalle) {
  migas([{ t: "Rubros", ir: () => verGrilla(null) }, { t: "enlace no encontrado" }]);
  const v = $("#vista");
  v.replaceChildren(el("p", "vacio", titulo));
  if (detalle) v.append(el("p", "nota", detalle));
}

/* Las navegaciones se ENCOLAN. Atrás-Atrás rápido lanza dos pinturas, las
 * dos piden datos por la red, y sin encolar la que termine última es la que
 * queda en pantalla aunque no sea la que la URL pide: una vista con la URL
 * de otra, que es justamente lo que esta tanda vino a arreglar. Encoladas,
 * la última pedida es la última pintada. */
let EN_CURSO = Promise.resolve();

function navegar(r) {
  /* Los dos brazos del `then` son el mismo a propósito: si una pintura
   * fallara, la cadena tiene que seguir viva o el panel se queda sordo al
   * historial para siempre. */
  EN_CURSO = EN_CURSO.then(() => pintarRuta(r), () => pintarRuta(r));
  return EN_CURSO;
}

/** Pinta la vista que `r` nombra.
 *
 *  Único sitio que decide qué mostrar cuando lo que el enlace pide no
 *  existe, y por eso el único que tiene que acertar.
 */
async function pintarRuta(r) {
  try {
    if (r.vista === "categoria") {
      /* Existe o no lo dice el servidor al pedirla: una categoría que no está
       * en la lista de la grilla se abre igual, y un `not_found` real cae al
       * `catch` de abajo, que muestra el enlace roto. */
      return await verCategoria(r.categoria);
    }
    if (r.vista === "celda") {
      return await verCelda(r.brand_id, r.plataforma, undefined, r.categoria);
    }
    if (r.vista === "respuestas") {
      return await verRespuestas(r.brand_id, r.categoria,
        { plataforma: r.plataforma, pregunta: r.pregunta, perfil: r.perfil });
    }
    if (r.vista === "marca") return await verMarca(r.brand_id, r.categoria, { vs: r.vs, cartera: r.cartera });
    return await verGrilla(null);
  } catch (e) {
    /* `not_found` del envelope C5 es la respuesta del servidor a «ese
     * identificador no existe», y se puede DECIR con su nombre. Cualquier
     * otra falla es del servidor o de la red y merece otra frase: confundir
     * «no existe» con «no contestó» manda a buscar el error al lugar
     * equivocado. */
    if (e && e.codigo === "not_found") {
      return enlaceRoto(
        `No se encontró lo que pide el enlace: ${e.message}`,
        "Puede que el identificador esté mal escrito, o que ya no esté en " +
        "esta corrida.");
    }
    return enlaceRoto(
      `No se pudo cargar: ${e.message}`,
      "Esto no es el enlace: el servidor no contestó lo que se le pidió.");
  }
}

/* Falsa hasta la primera pintura. Sin esto, un enlace pegado a la grilla
 * —`#/categorias`, que es lo que `ruta` dice al arrancar— se saltaría la
 * pintura por «ya estás ahí» y la pantalla quedaría en blanco. */
let PINTADA = false;

/* Si el oyente de `hashchange` ya está puesto. Ver `cargarElPanel`. */
let OYENDO_EL_HASH = false;

/** La vista la decide la URL: arranque, enlace pegado, Atrás y Adelante.
 *
 *  Normaliza antes de pintar, con `replaceState`, que NO crea una entrada:
 *  así la dirección que queda es la canónica de lo que se está mostrando y
 *  no una variante que diga otra cosa.
 */
async function irAlHash() {
  const r = hashARuta(location.hash);
  if (!r) {
    PINTADA = true;
    /* El fragmento malo se DEJA puesto: es la evidencia de qué se pegó mal.
     * Reescribirlo al ranking borraría la pregunta junto con el problema. */
    return enlaceRoto(
      `Ese enlace no lleva a ninguna vista del panel: «${location.hash}».`,
      "Las direcciones del panel son #/categorias, #/categoria/…, #/marca/…, " +
      "#/marca/…/respuestas y #/marca/…/superficie/….");
  }
  const canonico = rutaAHash(r);
  if (canonico !== location.hash) history.replaceState(null, "", canonico);
  /* Escribir `location.hash` dispara `hashchange`, así que esta función
   * corre también detrás de cada click. Si lo que la URL pide ya es lo que
   * hay en pantalla, no se vuelve a pedir el dato. */
  if (PINTADA && rutaAHash(ruta) === location.hash) return;
  PINTADA = true;
  await navegar(r);
}

/* ── Cuota de tráfico (429) ─────────────────────────────────────────────── */

/* El balanceador (Cloud Armor) corta con 429 y sin cuerpo útil cuando una IP
 * pasa su tope. No es un error del panel ni de la sesión: se dice tal cual,
 * en un aviso que no tapa nada, y la pantalla sigue como estaba. */
const TEXTO_CUOTA = "Cuota de tráfico alcanzada desde tu IP. Intenta de nuevo en un minuto.";
let AVISO_CUOTA = null;

function avisarCuota() {
  if (AVISO_CUOTA && document.body.contains(AVISO_CUOTA)) return;
  AVISO_CUOTA = el("div", "opinar-gracias aviso-cuota");
  AVISO_CUOTA.setAttribute("role", "alert");
  AVISO_CUOTA.append(el("p", null, TEXTO_CUOTA));
  document.body.append(AVISO_CUOTA);
  const aviso = AVISO_CUOTA;
  setTimeout(() => aviso.remove(), 60000);
}

/** El error de un 429: mensaje en llano, con su código para quien lo mire. */
function errorDeCuota() {
  avisarCuota();
  const e = new Error(TEXTO_CUOTA);
  e.codigo = "cuota";
  e.status = 429;
  return e;
}

/* ── Sesión ─────────────────────────────────────────────────────────────── */

async function pedir(url) {
  const r = await pedirCrudo(url, MODO_PUBLICO ? {} : { headers: { Authorization: `Bearer ${TOKEN}` } });
  /* Antes que el 401/403: un 429 no se arregla volviendo a entrar. */
  if (r.status === 429) throw errorDeCuota();
  /* Un 401 en modo local no se arregla volviendo a entrar: no hay a quién
   * pedirle credencial, así que reintentar sería un bucle infinito. Se deja
   * caer como error visible, que es lo que de verdad pasó.
   *
   * Fuera del modo local esto NO puede entrar en bucle, y quien lo impide es
   * `SESION_SILENCIOSA_USADA`: la segunda vuelta ya no saca un token de la
   * sesión viva, muestra el botón y espera un click. Sin esa guarda, un
   * token que el servidor rechaza SIEMPRE —emitido para otro proyecto de
   * Firebase— daría vueltas sin un solo mensaje, y en pantalla se vería
   * igual que un login roto. Hay un test que monta ese estado. */
  if (r.status === 401 && !AUTH_DESACTIVADA && !MODO_PUBLICO) {
    TOKEN = null; await entrar("La sesión venció."); return pedir(url);
  }
  /* Un 403 es LA CUENTA, no la credencial: el token se verificó bien y el
   * servidor dice que esa persona no entra. Y llega acá —no al gate— por un
   * camino concreto: la vía SILENCIOSA de `entrar` no pasa por
   * `laPuertaSeAbre`. Una sesión de Firebase viva entrega un token sin
   * preguntarle nada a nadie, así que a la cuenta a la que le sacaron el
   * acceso el «no» le llega recién en la primera petición de datos.
   *
   * Sin esta rama ve «No se pudo cargar: Acceso restringido…» en el área de
   * contenido, con el gate oculto y sin forma de intentar con otra cuenta:
   * exactamente el callejón que `/auth/puerta` vino a cerrar, una pantalla
   * más allá. Con ella ve el gate, que es lo único que sabe decir qué pasó
   * y ofrecer el login.
   *
   * **Es gemela de la de 401 y se apoya en la MISMA guarda.** A la segunda
   * vuelta `SESION_SILENCIOSA_USADA` ya es `true`, así que `entrar` no
   * vuelve a sacar el token de la sesión viva: muestra el botón y espera un
   * click. Por eso esto no puede dar vueltas en silencio — para que haya
   * una segunda petición tiene que apretar alguien.
   *
   * En modo local no se reintenta, por lo mismo que el 401: no hay a quién
   * pedirle credencial, y `entrar` sin configuración de Firebase devuelve
   * una promesa que no se resuelve nunca. Un 403 ahí es un error visible. */
  if (r.status === 403 && !AUTH_DESACTIVADA && !MODO_PUBLICO) {
    TOKEN = null;
    await entrar(TEXTO_SIN_ACCESO_EN_SESION, true);
    return pedir(url);
  }
  if (!r.ok) {
    const cuerpo = await r.json().catch(() => ({}));
    const e = new Error(cuerpo?.error?.message || `Error ${r.status}`);
    /* El código del envelope C5 viaja PEGADO al error. Es lo que distingue
     * «ese identificador no existe» —que se le puede decir al lector con su
     * nombre— de «el servidor se cayó», que es otra pantalla y manda a
     * buscar el problema a otra parte. El mensaje solo no alcanza: es
     * prosa, y mirarlo con una expresión regular sería adivinar. */
    e.codigo = cuerpo?.error?.code || null;
    e.status = r.status;
    throw e;
  }
  return r.json();
}

/** ¿Trae `/auth/config` una configuración de Firebase utilizable?
 *
 *  Se exige lo que `initializeApp` necesita de verdad. Un `apiKey` vacío no
 *  da un error claro del SDK: da un login que falla con un código críptico,
 *  y el usuario lee «no tengo permiso» cuando falta CONFIGURAR algo del
 *  servidor. */
function configUtilizable(f) {
  return f && f.apiKey && f.authDomain && f.projectId ? f : null;
}

/** El `firebase.auth()` listo, o `null` si el SDK no llegó a cargar.
 *
 *  Los `<script>` del SDK van con `defer`, así que pueden no estar todavía;
 *  y pueden no llegar nunca (sin red, un bloqueador). La espera es ACOTADA:
 *  un reintento infinito deja la pantalla en un login que nunca se monta y
 *  sin decir por qué. */
async function authDeFirebase() {
  if (AUTH) return AUTH;
  if (!configUtilizable(FIREBASE)) return null;
  for (let i = 0; i < 60 && !(window.firebase && firebase.auth); i++) {
    await new Promise((r) => setTimeout(r, 100));
  }
  if (!(window.firebase && firebase.auth)) return null;
  if (!firebase.apps.length) firebase.initializeApp(FIREBASE);
  AUTH = firebase.auth();
  return AUTH;
}

/** Un token fresco si YA hay sesión de Firebase, o `null`.
 *
 *  `onAuthStateChanged` siempre dispara una vez —con usuario o con `null`—
 *  así que esto no se queda colgado. */
async function credencialDeSesionViva() {
  const auth = await authDeFirebase();
  if (!auth) return null;
  const usuario = await new Promise((ok) => {
    const parar = auth.onAuthStateChanged((u) => { parar(); ok(u); });
  });
  if (!usuario) return null;
  try { return await usuario.getIdToken(true); } catch { return null; }
}

/* Una promesa que NO se resuelve nunca. Es el valor de retorno de `entrar`
 * cuando no hay login posible —falta la configuración, el SDK no cargó— y
 * tiene que ser explícito: `entrar` es `async`, así que un `return` pelado
 * RESUELVE, y quien la esperaba seguiría de largo a pedir `/api` sin
 * credencial. Eso es exactamente el mutante «el front se salta el login»,
 * que en pantalla se ve idéntico porque el 401 lo empuja de vuelta al gate.
 * El gate se queda puesto y el panel no pide nada: falla cerrado. */
const PARA_SIEMPRE = () => new Promise(() => {});

/** ¿El servidor abre el panel para esta credencial? 200 sí, 403 no.
 *
 *  Es lo que reemplaza a la comprobación de dominio que este archivo hacía
 *  solo. No puede hacerla solo: al panel entran cuentas @ejemplo.org y además
 *  cuentas de fuera dadas de alta, y quiénes son vive en el servidor y se
 *  queda ahí — mandarlo al navegador sería publicar quién tiene acceso en
 *  una respuesta que cualquiera con la URL puede leer.
 *
 *  `/auth/puerta` no trae datos del panel: trae un veredicto sobre la
 *  credencial que se le mandó, que es exactamente lo que hay que saber para
 *  decidir si mostrar el gate o entrar.
 *
 *  Un 403 es «esa cuenta no entra» y se contesta `false`. Cualquier OTRO
 *  error —un 500, una credencial que el servidor no pudo verificar— NO es
 *  eso, y se levanta: el `catch` del botón lo muestra con su código. Decirle
 *  «tu cuenta no entra» a alguien cuyo problema es que el servidor se cayó
 *  lo manda a buscar el problema al lugar equivocado. Y una falla de red
 *  sube como excepción por la misma razón.
 */
async function laPuertaSeAbre(credencial) {
  const r = await pedirCrudo("/auth/puerta", {
    headers: { Authorization: `Bearer ${credencial}` },
  });
  if (r.ok) return true;
  if (r.status === 403) return false;
  const cuerpo = await r.json().catch(() => ({}));
  throw new Error(cuerpo?.error?.message || `Error ${r.status}`);
}

/* `async` y no `new Promise(async …)`: un executor asíncrono se traga
 * cualquier excepción anterior al primer `try`, y una falla de
 * `initializeApp` quedaría como una pantalla congelada sin un solo rastro. */
const PIDE_EL_ACCESO = "Por ahora el acceso es solo para personas autorizadas. " +
  "Pide el acceso a quien te invitó.";
const TEXTO_SIN_ACCESO_EN_SESION = `Esta cuenta todavía no tiene acceso. ${PIDE_EL_ACCESO} ` +
  "También puedes cerrar la sesión y entrar con otra cuenta.";

/* ── La sesión en el modo interno ────────────────────────────────────────
 *
 * En la entrada interna el panel no tiene login propio: usa la sesión de
 * Firebase que la entrada abrió en este mismo origen (la misma
 * aplicación de Firebase, así que el SDK la encuentra sola). Sin sesión, o
 * con una cuenta sin acceso, no hay botón de Google acá: se manda a entrar
 * por el inicio de la entrada interna, que es donde está el login.
 *
 * La sesión se renueva sola (`getIdToken(true)`), a lo más una vez cada
 * `RENUEVA_CADA_MS`: si el servidor rechazara siempre el token, reintentar
 * sin tope sería un bucle mudo. */
const RENUEVA_CADA_MS = 30000;
let ULTIMA_RENOVACION = -Infinity;
const TEXTO_SIN_SESION_INTERNA = "Para ver el panel, inicia sesión con tu cuenta de la organización.";
const TEXTO_SIN_ACCESO_INTERNO = "Esta cuenta no tiene acceso al panel. Entra con tu cuenta de la organización.";

async function entrarInterno(motivo, sinAcceso) {
  if (!sinAcceso && Date.now() - ULTIMA_RENOVACION > RENUEVA_CADA_MS) {
    ULTIMA_RENOVACION = Date.now();
    const viva = await credencialDeSesionViva();
    if (viva) {
      TOKEN = viva;
      $("#login").hidden = true;
      return;
    }
  }
  $("#login").hidden = false;
  $("#login-msg").textContent = sinAcceso ? TEXTO_SIN_ACCESO_INTERNO : TEXTO_SIN_SESION_INTERNA;
  const ranura = $("#login-btn");
  ranura.hidden = false;
  const ir = el("a", "btn-login", "Ir a iniciar sesión");
  /* El inicio de la entrada interna: la raíz del origen, fuera del prefijo. */
  ir.href = "/";
  ranura.replaceChildren(ir);
  return PARA_SIEMPRE();
}

async function entrar(motivo, conCierre = false) {
  if (MODO_INTERNO) return entrarInterno(motivo, conCierre);
  $("#login").hidden = false;
  const msg = $("#login-msg");
  const ranura = $("#login-btn");

  if (!configUtilizable(FIREBASE)) {
    /* Falla declarada en vez de un botón que no hace nada: el usuario
     * tiene que saber que falta configurar algo del servidor, no que él no
     * tiene permiso. */
    msg.textContent = "El acceso no está configurado: el servidor no " +
      "entregó la configuración de Firebase. No es un problema de tu cuenta.";
    ranura.hidden = true;
    return PARA_SIEMPRE();
  }

  const auth = await authDeFirebase();
  if (!auth) {
    msg.textContent = "No se pudo cargar el login de Firebase. " +
      "Revisa la conexión y recarga.";
    ranura.hidden = true;
    return PARA_SIEMPRE();
  }

  if (!SESION_SILENCIOSA_USADA) {
    SESION_SILENCIOSA_USADA = true;
    const silenciosa = await credencialDeSesionViva();
    if (silenciosa) {
      TOKEN = silenciosa;
      $("#login").hidden = true;
      return;
    }
  }

  msg.textContent = motivo || "Ingresa con tu cuenta de Google.";
  ranura.hidden = false;
  ranura.replaceChildren();
  const boton = el("button", "btn-login", "Entrar con Google");
  boton.type = "button";
  ranura.append(boton);
  if (conCierre) {
    /* Ante «sin acceso» con la sesión viva: una salida a la vista. Cierra la
     * sesión del proveedor (no solo suelta la credencial) para que la
     * siguiente entrada pueda ser con otra cuenta. */
    const cerrar = el("button", "btn-login btn-secundario", "Cerrar sesión");
    cerrar.type = "button";
    cerrar.addEventListener("click", async () => {
      cerrar.disabled = true;
      try { await auth.signOut(); } catch { /* se dice abajo */ }
      olvidarLoGuardado();
      SESION_SILENCIOSA_USADA = true;
      msg.textContent = "Cerraste la sesión. Para entrar, usa una cuenta con acceso.";
      cerrar.remove();
    });
    ranura.append(cerrar);
  }

  await new Promise((resolve) => boton.addEventListener("click", async () => {
    boton.disabled = true;
    try {
      const proveedor = new firebase.auth.GoogleAuthProvider();
      /* SIN `hd`. Ese parámetro filtra el selector de cuentas de Google a
       * un dominio, y al panel entran también cuentas de fuera de
       * @ejemplo.org dadas de alta: con `hd` puesto, la cuenta con la que
       * tienen que entrar no aparece en la lista para elegirla. No se pierde ningún control
       * al sacarlo — nunca fue uno: era una PISTA para el selector, se
       * puede saltar desde el cliente, y quien decide es el servidor. */
      const r = await auth.signInWithPopup(proveedor);
      const correo = (r.user && r.user.email) || "";
      const credencial = await r.user.getIdToken();
      if (!(await laPuertaSeAbre(credencial))) {
        /* Se le PREGUNTA al servidor antes de pedir un dato, para poder
         * decir qué pasó. Un 403 a secas, con la sesión de Firebase ya
         * puesta, deja al usuario mirando un error sin saber que entró con
         * la cuenta equivocada.
         *
         * Mirar el dominio del correo acá no alcanza: al panel también
         * entran cuentas de fuera del dominio dadas de alta, y quiénes son
         * NO viaja al navegador. Lo que
         * el navegador sabe es el veredicto sobre ESTA credencial, que es
         * lo único que necesita para escribir el mensaje. */
        await auth.signOut();
        msg.textContent =
          `Tu cuenta (${correo}) todavía no tiene acceso. ${PIDE_EL_ACCESO}`;
        boton.disabled = false;
        return;
      }
      TOKEN = credencial;
      $("#login").hidden = true;
      resolve();
    } catch (e) {
      const codigo = (e && e.code) || "";
      /* El usuario cerró el popup a propósito: no es un error que reportar. */
      if (codigo !== "auth/popup-closed-by-user" &&
          codigo !== "auth/cancelled-popup-request") {
        /* El código SIEMPRE se muestra: sin él una falla de login es
         * indistinguible de otra y no hay con qué pedir ayuda. */
        msg.textContent = codigo === "auth/unauthorized-domain"
          ? "Este origen no está autorizado en Firebase. Abre el panel en " +
            "http://localhost:PUERTO y no en la IP de loopback: para " +
            "Firebase son orígenes distintos y el autorizado es localhost."
          : `No se pudo entrar: ${codigo || e.message}`;
      }
      boton.disabled = false;
    }
  }));
}

/* ── Salir ────────────────────────────────────────────────────────────────
 *
 * **Salir es cerrar la sesión del proveedor, no soltar el token.** Si acá
 * solo se pusiera `TOKEN = null`, la sesión de Firebase seguiría viva en
 * este navegador y la vía silenciosa de `entrar` la encontraría en el
 * siguiente arranque: el panel volvería a abrirse solo, sin preguntarle
 * nada a nadie. Lo peor es que las dos cosas se ven IGUAL en el momento
 * —aparece el gate—, y la diferencia recién se nota al recargar, con los
 * datos de la persona anterior otra vez en pantalla. El caso es concreto y
 * es el del piloto: alguien presta su pantalla en una reunión y tiene que
 * poder sacar sus datos de ahí.
 *
 * De ahí el orden: primero `signOut`, que es lo único que no se puede
 * deshacer desde acá, y recién después lo nuestro. Y si `signOut` falla se
 * DICE, en vez de afirmar que la sesión se cerró: el panel suelta igual su
 * credencial —que es lo que sí está en su mano— pero quien se va tiene que
 * enterarse de que la sesión de Google sigue en pie.
 */

/** Todo lo que este panel haya dejado guardado en el navegador.
 *
 *  Hoy no deja nada: no hay un solo `setItem` en este archivo, y lo que
 *  guarda la sesión lo guarda el SDK bajo su propia clave —que no es
 *  nuestra, y la cierra `signOut`—. Se barre igual y ENTERO, sin lista de
 *  claves: una lista solo borra lo que alguien se acordó de anotar, y el
 *  día que esta pantalla guarde un filtro o un borrador, el que se olvide
 *  de anotar es justo el que queda puesto para el siguiente que mire este
 *  navegador. El origen es de este panel y de nadie más.
 *
 *  Un almacenamiento bloqueado —ventana privada, datos de sitio apagados—
 *  tira al tocarlo. Eso no puede voltear la salida: lo que de verdad
 *  importa ya pasó en `signOut`, y si no se puede guardar tampoco había
 *  nada guardado. */
function olvidarLoGuardado() {
  for (const almacen of [window.localStorage, window.sessionStorage]) {
    try { almacen.clear(); } catch { /* bloqueado: no hay qué borrar */ }
  }
}

/** La pantalla, vacía. Nada de quien se fue queda pintado detrás del gate.
 *
 *  El gate es opaco y cubre el viewport, así que esto no se ve — y es
 *  exactamente por eso que hay que hacerlo: lo que no se ve es lo que queda
 *  vivo. Sin esto, un `Escape` mal puesto, un `hidden` que alguien saque
 *  mañana o simplemente el DOM abierto en las herramientas del navegador
 *  muestran la pantalla anterior entera.
 *
 *  **Incluye el fragmento de la URL.** `#/marca/falabella` nombra al
 *  cliente que se estaba mirando y la barra de direcciones sale en la misma
 *  foto que la pantalla. Se reescribe con `replaceState`, que no crea
 *  entrada de historial ni dispara `hashchange` — escribir `location.hash`
 *  haría las dos cosas y mandaría a repintar justo lo que se está vaciando.
 */
function vaciarLaPantalla() {
  GRILLA = null;
  GRILLA_PREVIA = null;
  /* Vuelve a «nunca se pintó»: si quedara en `true`, al volver a entrar
   * `irAlHash` vería que la URL ya dice lo que `ruta` dice y se saltaría la
   * pintura, dejando la pantalla en blanco detrás del gate que se cierra. */
  PINTADA = false;
  VISTA_CONTADA = null;
  ruta = { vista: "grilla", categoria: null, brand_id: null, plataforma: null };
  history.replaceState(null, "", location.pathname + location.search);
  pintarCorrida(null);
  pintarMedicion(null);
  pintarVeredicto(null);
  migas([]);
  $("#vista").replaceChildren();
  /* El formulario de opinar se cierra ANTES de ocultar su botón: al
   * cerrarse le devuelve el foco, y devolverle el foco a un elemento con
   * `hidden` lo deja en ninguna parte. */
  if ($("#opinar")) cerrarOpinar();
  const opinar = $("#opinar-btn");
  if (opinar) opinar.hidden = true;
  $("#salir").hidden = true;
}

async function salir() {
  const boton = $("#salir");
  boton.disabled = true;
  let cerrada = true;
  let falla = "";
  try {
    const auth = await authDeFirebase();
    /* Sin SDK no hay forma de cerrar nada, y callarlo sería lo mismo que
     * mentir: se sigue —soltar la credencial igual es mejor que no soltar
     * nada— pero se avisa. */
    if (auth) await auth.signOut(); else cerrada = false;
  } catch (e) {
    cerrada = false;
    falla = (e && (e.code || e.message)) || "";
  }
  TOKEN = null;
  /* La vía silenciosa NO se rehabilita. Con la sesión recién cerrada no
   * encontraría nada; y si algo encontrara sería porque `signOut` no hizo
   * lo que dice, y entrar sola justo ahí es el defecto que esta función
   * vino a evitar. Lo que se muestra es el botón, que exige un acto de
   * quien esté delante de la pantalla. */
  SESION_SILENCIOSA_USADA = true;
  olvidarLoGuardado();
  vaciarLaPantalla();
  boton.disabled = false;
  await entrar(cerrada
    ? "Cerraste la sesión."
    : "Este panel soltó tu credencial, pero NO se pudo cerrar la sesión de " +
      `Google en este navegador${falla ? ` (${falla})` : ""}. Ciérrala desde ` +
      "tu cuenta de Google antes de dejar la pantalla.");
  await cargarElPanel();
}

/** Deja el botón de salir listo, o lo deja fuera si no hay de dónde salir.
 *
 *  En modo local no hay sesión que cerrar —no hay Firebase— y tampoco a
 *  quién volver a pedirle una: `entrar` sin configuración devuelve una
 *  promesa que no se resuelve nunca. Un botón que deja la pantalla en un
 *  gate que nadie puede abrir es peor que no tener botón. */
function montarSalir() {
  const boton = $("#salir");
  if (AUTH_DESACTIVADA || MODO_PUBLICO) return;
  boton.hidden = false;
  if (boton.dataset.listo) return;
  boton.dataset.listo = "1";
  /* El manejador no devuelve la promesa: un `await` acá dejaría la salida
   * colgada hasta que alguien vuelva a entrar, y nadie la espera. */
  boton.addEventListener("click", () => { salir(); });
}

/** Conecta el selector de tema de la cabecera con `window.temaPanel` (el
 *  script de `index.html`, que es quien decide y recuerda el tema). Aquí solo
 *  se marca cuál está elegido y se reenvía el clic. Sin `temaPanel` el
 *  selector no sirve para nada: se oculta. */
function montarTema() {
  const caja = $("#tema");
  if (!caja) return;
  const tema = window.temaPanel;
  if (!tema) { caja.hidden = true; return; }
  if (caja.dataset.listo) return;
  caja.dataset.listo = "1";
  const marcar = () => {
    for (const b of caja.querySelectorAll("[data-tema-op]")) {
      /* Marcado el tema que se ve: el elegido o, sin elección, el del dispositivo. */
      b.setAttribute("aria-pressed", String(b.dataset.temaOp === tema.resuelto()));
    }
  };
  for (const b of caja.querySelectorAll("[data-tema-op]")) {
    b.addEventListener("click", () => tema.elegir(b.dataset.temaOp));
  }
  document.addEventListener("tema-panel", marcar);
  document.addEventListener("tema-panel", repintarLogos);
  marcar();
}

/** La cabecera de «Según la IA»: el logo y «Volver a todos los rubros»
 *  llevan a la lista de rubros. Una sola vez por carga. */
function montarCabecera() {
  for (const id of ["sia-logo", "volver-rubros"]) {
    const b = document.getElementById(id);
    if (!b || b.dataset.listo) continue;
    b.dataset.listo = "1";
    b.addEventListener("click", () => (id === "volver-rubros" && VOLVER_DE_CABECERA ? VOLVER_DE_CABECERA.ir() : verGrilla(null)));
  }
  medirCabecera();
  animarCabecera();
  menuDeCabecera();
  vigilarLetraMinima();
  if (document.body && document.body.dataset && !document.body.dataset.compacto) {
    document.body.dataset.compacto = "1";
    document.addEventListener("scroll", revisarCompacto, { passive: true });
    window.addEventListener("resize", revisarCompacto, { passive: true });
  }
}

/* ── Letra mínima en los gráficos ──
 * Los SVG de la ficha se escalan con su caja y, desde la tableta, algunos textos
 * (anillos del radar, eje y rótulos de la franja, «Promedio») quedaban en 8–9,5 px.
 * Cada texto se agranda lo justo para verse a `LETRA_MINIMA.px` en pantalla. En el
 * teléfono los gráficos tienen su propio tamaño y no se tocan. */
const LETRA_MINIMA = { px: 11, tolerancia: 0.05, desde: "(min-width: 621px)" };
/** El tamaño, en unidades del SVG, con que un texto de tamaño `base` se ve a
 *  `LETRA_MINIMA.px` con la escala `escala`; `null` si ya se ve así o más. */
function letraParaVerse(base, escala) {
  if (!(base > 0) || !(escala > 0) || base * escala >= LETRA_MINIMA.px - LETRA_MINIMA.tolerancia) return null;
  return Number((LETRA_MINIMA.px / escala).toFixed(2));
}
function letraMinima() {
  const vista = document.getElementById("vista");
  if (!vista || !window.matchMedia) return;
  const ancho = window.matchMedia(LETRA_MINIMA.desde).matches;
  const cambiadas = new Set();
  for (const t of vista.querySelectorAll(".ficha svg text, .ficha svg tspan")) {
    if (t.dataset.fsBase === undefined) {
      t.style.removeProperty("font-size");
      t.dataset.fsBase = String(parseFloat(getComputedStyle(t).fontSize) || 0);
    }
    const m = ancho && t.getScreenCTM ? t.getScreenCTM() : null;
    const tam = m ? letraParaVerse(Number(t.dataset.fsBase), Math.hypot(m.a, m.b)) : null;
    const antes = t.style.fontSize;
    if (tam) t.style.fontSize = `${tam}px`;
    else t.style.removeProperty("font-size");
    if (t.style.fontSize !== antes) cambiadas.add(t.closest(".franja-caja"));
  }
  /* La franja acomoda sus rótulos según lo que miden: con otra letra, se acomodan de nuevo. */
  cambiadas.forEach((c) => { if (c && typeof c._remedir === "function") c._remedir(); });
}
let LETRA_MINIMA_VIGILADA = false;
function vigilarLetraMinima() {
  const vista = document.getElementById("vista");
  if (LETRA_MINIMA_VIGILADA || !vista || typeof MutationObserver !== "function" || typeof requestAnimationFrame !== "function") return;
  LETRA_MINIMA_VIGILADA = true;
  let pendiente = 0;
  const pronto = () => { if (!pendiente) pendiente = requestAnimationFrame(() => { pendiente = 0; letraMinima(); }); };
  new MutationObserver(pronto).observe(vista, { childList: true, subtree: true });
  window.addEventListener("resize", pronto, { passive: true });
}

/** El alto real de la cabecera, en `--cg-cab`: lo que va pegado arriba
 *  (la barra de la ficha, «volver» del rubro) se ubica justo debajo. */
function medirCabecera() {
  const cab = document.querySelector(".cabecera");
  const raiz = document.documentElement;
  if (!cab || !raiz || !raiz.style || typeof cab.getBoundingClientRect !== "function") return;
  const poner = () => raiz.style.setProperty("--cg-cab", `${Math.round(cab.getBoundingClientRect().height)}px`);
  poner();
  if (typeof ResizeObserver === "function") new ResizeObserver(poner).observe(cab);
}

/** La cabecera parte transparente sobre la portada y se vuelve negra con el
 *  scroll (opacidad plena a los 260 px, `--cab-a`). Sin portada en la vista,
 *  queda negra desde arriba. Una sola vez por carga. */
function animarCabecera() {
  const cab = document.querySelector(".cabecera");
  if (!cab || cab.dataset.cabA || !cab.style || typeof requestAnimationFrame !== "function") return;
  cab.dataset.cabA = "1";
  let ultimo = -1;
  const desplazado = () => {
    let y = Math.max(window.scrollY || 0, document.documentElement.scrollTop || 0, document.body.scrollTop || 0);
    const vista = document.getElementById("vista");
    if (vista) y = Math.max(y, -vista.getBoundingClientRect().top);
    return y;
  };
  const poner = () => {
    const a = document.querySelector(".cg-portada") ? Math.min(1, desplazado() / 260) : 1;
    const k = Math.round(a * 200);
    if (k !== ultimo) { ultimo = k; cab.style.setProperty("--cab-a", (k / 200).toFixed(3)); }
  };
  poner();
  document.addEventListener("scroll", poner, { passive: true, capture: true });
  window.addEventListener("resize", poner, { passive: true });
  if (typeof MutationObserver === "function" && document.getElementById("vista")) {
    new MutationObserver(poner).observe(document.getElementById("vista"), { childList: true });
  }
}

/** Hasta `MENU_DE_CABECERA` (el mismo corte de la portada): la cabecera deja solo el logo y un botón de menú; la historia,
 *  la metodología, el enlace de la empresa, el tema y «Salir» pasan a un menú
 *  desplegable. En pantallas anchas vuelven a su lugar. Una sola vez. */
const MENU_DE_CABECERA = "(max-width: 760px)";
function menuDeCabecera() {
  const cab = document.querySelector(".cabecera");
  if (!cab || cab.querySelector(".sia-menu-btn") || !window.matchMedia) return;
  const piezas = [".sia-historia", ".sia-sep", ".sia-metodologia", ".sia-web-empresa", ".tema", ".btn-salir"]
    .map((s) => cab.querySelector(s)).filter(Boolean);
  if (!piezas.length) return;
  const marcas = piezas.map((p) => { const m = document.createComment("menu"); p.before(m); return m; });
  const btn = el("button", "sia-menu-btn");
  btn.type = "button";
  btn.setAttribute("aria-label", "Menú");
  btn.setAttribute("aria-expanded", "false");
  btn.setAttribute("aria-controls", "sia-menu");
  btn.append(el("i"), el("i"), el("i"));
  const menu = el("div", "sia-menu");
  menu.id = "sia-menu";
  menu.hidden = true;
  cab.append(btn, menu);
  const abrir = (si) => { menu.hidden = !si; btn.setAttribute("aria-expanded", si ? "true" : "false"); cab.classList.toggle("sia-menu-abierto", si); };
  btn.addEventListener("click", (e) => { e.stopPropagation(); abrir(menu.hidden); });
  /* Un enlace o «Salir» cierran el menú; el tema no (el cambio se ve al momento). */
  menu.addEventListener("click", (e) => { if (e.target.closest("a, .btn-salir")) abrir(false); });
  document.addEventListener("click", (e) => { if (!menu.hidden && !menu.contains(e.target) && e.target !== btn) abrir(false); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !menu.hidden) { abrir(false); btn.focus(); } });
  const mq = window.matchMedia(MENU_DE_CABECERA);
  const acomodar = () => {
    if (mq.matches) menu.append(...piezas);
    else { piezas.forEach((p, i) => marcas[i].after(p)); abrir(false); }
  };
  if (mq.addEventListener) mq.addEventListener("change", acomodar); else if (mq.addListener) mq.addListener(acomodar);
  acomodar();
}

/** Al empezar el scroll, la barra de la ficha («Volver al rubro», el logo,
 *  el nombre y «Comparar») y el «volver» del rubro pasan a su forma compacta. */
/* ── Entrada de los medidores ──
 * Al aparecer en pantalla, el arco y la cifra ya crecen desde cero (`enMovimiento`);
 * después aparecen el promedio (raya, pin y etiqueta) y la diferencia. Una sola
 * vez por medidor; nada si el sistema pide menos movimiento. Las animaciones
 * son de la Web Animations API con `fill: "backwards"`: al terminar no queda
 * ningún estilo puesto, así que el estado final es el mismo que sin ellas. */
const ENTRADA_DEL_MEDIDOR = { esperaMs: 700, duracionMs: 500, subidaPx: 6, curva: [0.2, 0.7, 0.2, 1] };
function animarEntradaDelMedidor(m) {
  if (SIN_MOVIMIENTO() || typeof m.animate !== "function") return;
  const { esperaMs, duracionMs, subidaPx } = ENTRADA_DEL_MEDIDOR;
  m.querySelectorAll(".prom-raya, .prom-halo, .prom-pin, .prom-etq, .vs-rot").forEach((n) => {
    if (typeof n.animate === "function") n.animate([{ opacity: 0 }, { opacity: 1 }], { duration: duracionMs, delay: esperaMs, easing: "ease-out", fill: "backwards" });
  });
  const dif = m.querySelector(".dif");
  if (dif && typeof dif.animate === "function") {
    dif.animate([{ opacity: 0, translate: `0 ${subidaPx}px` }, { opacity: 1, translate: "0 0" }],
      { duration: duracionMs, delay: esperaMs + duracionMs / 2, easing: `cubic-bezier(${ENTRADA_DEL_MEDIDOR.curva.join(",")})`, fill: "backwards" });
  }
}
function vigilarEntradaDeMedidores(raiz) {
  if (SIN_MOVIMIENTO() || !raiz || typeof raiz.querySelectorAll !== "function") return;
  const medidores = [...raiz.querySelectorAll(".medidor")];
  if (typeof IntersectionObserver !== "function") { medidores.forEach(animarEntradaDelMedidor); return; }
  const vigia = new IntersectionObserver((entradas) => {
    for (const en of entradas) {
      if (!en.isIntersecting) continue;
      vigia.unobserve(en.target);
      animarEntradaDelMedidor(en.target);
    }
  }, { threshold: 0.35 });
  medidores.forEach((m) => vigia.observe(m));
}

let COMPACTO_PENDIENTE = 0;
function revisarCompacto() {
  if (COMPACTO_PENDIENTE) return;
  COMPACTO_PENDIENTE = requestAnimationFrame(() => {
    COMPACTO_PENDIENTE = 0;
    const vista = $("#vista");
    if (!vista) return;
    let fichaCompacta = false;
    for (const ancla of vista.querySelectorAll(".ficha > .cg-ancla")) {
      /* Compacta en cuanto la cabecera de la marca empieza a subir. */
      const cab = ancla.nextElementSibling && ancla.nextElementSibling.firstElementChild;
      const ref = cab ? cab.getBoundingClientRect().top : ancla.parentElement.getBoundingClientRect().top;
      const c = ancla.getBoundingClientRect().top - ref > -60;
      ancla.classList.toggle("cg-compacto", c);
      fichaCompacta = fichaCompacta || c;
    }
    for (const v of vista.querySelectorAll(".cg-volver-ficha")) v.classList.toggle("cg-compacto", fichaCompacta);
    for (const v of vista.querySelectorAll(".cg-des-ancla")) {
      const sig = v.nextElementSibling;
      if (!sig) continue;
      /* Se mide desde el borde superior del ancla (el inferior cambia al
       * achicarse el botón) y con histéresis: se achica pasados 30 px y vuelve
       * a crecer bajo 10. Sin esto, al achicarse la página se acorta, el
       * navegador corrige el scroll y el botón vibraba. */
      const solape = v.getBoundingClientRect().top + 40 - sig.getBoundingClientRect().top;
      v.classList.toggle("cg-compacto", v.classList.contains("cg-compacto") ? solape > 10 : solape > 30);
    }
  });
}

/* ── Utilidades de dibujo ───────────────────────────────────────────────── */

function el(tag, clase, texto) {
  const n = document.createElement(tag);
  if (clase) n.className = clase;
  if (texto !== undefined && texto !== null) n.textContent = String(texto);
  return n;
}

const num = (v, d = 1) =>
  v === null || v === undefined ? "—" : Number(v).toFixed(d).replace(".", ",");

/** «1 respuesta» / «2 respuestas». La concordancia sale del conteo.
 *
 *  Solo lo usan las frases que cuentan lo que quedó en pantalla —las que
 *  este archivo sigue escribiendo—: el resto de las etiquetas vienen ya
 *  concordadas del servidor. */
const plural = (n, singular, plural_) => `${n} ${n === 1 ? singular : plural_}`;

/** El cuadro de la marca: imagen si hay, monograma si no.
 *
 *  El monograma NO es el plan B. Usa la misma caja, el mismo radio y el
 *  mismo tamaño que una imagen, porque va a haber marcas con
 *  `confianza: ninguna` y eso es un resultado esperado del dominio de
 *  logos, no un fallo. Una categoría entera sin logos tiene que verse
 *  igual de terminada que una con todos.
 *
 *  Y si la imagen existe pero no carga, el `onerror` cae al monograma en
 *  el acto: el fallback ya viaja en el payload, no hay que ir a buscarlo.
 */
/* Mientras vale `true`, `cuadroMarca` no pide la imagen: la deja anotada en
 * `data-src`. Lo activa `tarjetaDeCategoria` solo al armar el dorso. */
let DIFERIR_LOGOS = false;

/** Qué se pinta de un logo con el tema vigente: la dirección de la imagen y el
 *  papel del cuadro. Cada marca trae dos versiones —`logo` para el tema claro y
 *  `logo.oscuro` para el oscuro—, y las dos las decide el SERVIDOR.
 *  Papel: "" = el del tema; "claro" = papel claro fijo (el logo no se lee sobre
 *  el casi negro del tema oscuro y conserva su papel claro); "oscuro" = papel
 *  oscuro fijo (variante blanca sin versión clara). Sin `oscuro` en el payload
 *  (servidor viejo), el tema oscuro deja el logo sobre papel claro. */
function versionDeLogo(logo) {
  const raiz = document.documentElement;
  const enOscuro = !!raiz && raiz.getAttribute("data-tema") === "oscuro";
  if (enOscuro && logo.oscuro) {
    const v = logo.oscuro;
    return {
      direccion: aBase(v.url || `/static/logos/${encodeURIComponent(v.archivo)}`),
      papel: v.fondo === "claro" ? "claro" : "",
    };
  }
  return {
    direccion: aBase(logo.url || `/static/logos/${encodeURIComponent(logo.archivo)}`),
    papel: logo.fondo === "oscuro" ? "oscuro" : (enOscuro ? "claro" : ""),
  };
}

/** Pone en `img` la versión que corresponde al tema. `diferir`: la imagen no se
 *  pide todavía; su dirección queda anotada en `data-src` (`revelarLogos` la
 *  pide). Un logo del dorso aún sin pedir solo cambia su dirección anotada. */
function pintarLogo(img, logo, diferir) {
  const v = versionDeLogo(logo);
  img.className = img.className.split(/\s+/)
    .filter((c) => c && c !== "en-claro" && c !== "en-oscuro")
    .concat(v.papel ? [`en-${v.papel}`] : []).join(" ");
  if (img.logoDireccion === v.direccion) return;
  img.logoDireccion = v.direccion;
  if (diferir || img.dataset.src !== undefined) img.dataset.src = v.direccion;
  else img.src = v.direccion;
}

/** Repinta todos los logos de la pantalla con el tema nuevo, sin recargar. */
function repintarLogos() {
  for (const img of document.querySelectorAll("img.logo")) {
    if (img.logoDatos) pintarLogo(img, img.logoDatos);
  }
}

/** `alFallar(caja)`: qué hacer si la imagen no carga (si no se dice, entra el
 *  monograma en su lugar). */
function cuadroMarca(logo, nombre, alFallar) {
  const caja = el("div", "caja-logo");
  const mono = () => {
    const m = el("div", "monograma", logo.iniciales);
    m.style.background = logo.color;
    m.title = nombre;
    return m;
  };
  if (logo.archivo) {
    const img = el("img", "logo");
    img.logoDatos = logo;
    /* Los logos del dorso de una tarjeta no se ven hasta que la tarjeta se
     * da vuelta, y `loading="lazy"` no los frena: el dorso está en la página
     * y el navegador los pide todos juntos con la grilla. Se dejan anotados y
     * `revelarLogos` los pide cuando el dorso se muestra. */
    pintarLogo(img, logo, DIFERIR_LOGOS);
    img.alt = nombre;
    img.loading = "lazy";
    /* Si el archivo está en el YAML pero no carga, el monograma entra en el
     * acto: el fallback ya viaja en el payload, no hay que ir a buscarlo. */
    img.onerror = () => (alFallar ? alFallar(caja) : img.replaceWith(mono()));
    caja.append(img);
  } else {
    caja.append(mono());
  }
  /* La marca de «todavía no confirmado». La decide el SERVIDOR (`provisorio`)
   * y no este archivo leyendo el nivel: así un nivel nuevo del contrato de
   * logos —`estimada` es el que viene— no obliga a tocar el front.
   *
   * La señal visual no es solo color: el CSS pone borde discontinuo y
   * esquina doblada, que sobreviven en blanco y negro y en papel. */
  if (logo.provisorio) {
    caja.classList.add("provisorio");
    caja.title = logo.motivo
      ? `Logo sin confirmar — ${logo.motivo}`
      : "Logo sin confirmar: es la mejor coincidencia encontrada, todavía sin verificar.";
  }
  return caja;
}

/** El puntaje como cifra, distinguiendo el CERO MEDIDO del hueco.
 *
 *  Un 0 significa que ninguna de las respuestas de su categoría nombró a la
 *  marca: es una observación, no un dato faltante. Si no se dibujan
 *  distinto, los dos terminan en la misma celda vacía — por eso el cero
 *  lleva su denominador pegado y el hueco dice que no hay dato.
 *
 *  Cuántas respuestas eran lo dice `v.respuestas`, que viene del dato: ese
 *  número ya cambió de 36 a 18 cuando el corpus pasó a un solo reactivo, y
 *  escribirlo acá habría dejado la frase mintiendo sin ponerse roja.
 */
function celdaPuntaje(v) {
  const c = el("div", "cifra");
  if (v.sin_dato) { c.classList.add("sin-dato"); c.textContent = "sin dato"; return c; }
  if (v.cero_medido) {
    c.classList.add("cero-medido");
    c.append(el("span", null, "0"));
    const d = el("span", "denominador", ` · 0 de ${v.respuestas}`);
    c.append(d);
    c.title = `Cero medido: ninguna de las ${v.respuestas} respuestas de su rubro la nombró.`;
    return c;
  }
  c.append(el("span", null, num(v.valor)));
  c.append(el("span", "unidad", " /100"));
  return c;
}

/* ── Migas ──────────────────────────────────────────────────────────────── */

function migas(pasos) {
  const n = $("#migas");
  n.replaceChildren();
  pasos.forEach((p, i) => {
    if (i) n.append(el("span", "sep", "›"));
    if (p.ir) {
      const b = el("button", null, p.t);
      b.onclick = p.ir;
      n.append(b);
    } else n.append(el("span", "aqui", p.t));
  });
}

/** De qué corrida son estas cifras y cuándo se calcularon.
 *
 *  Acá había un string escrito a mano —«batería Alpha · dimensión
 *  Visibilidad»— en el único elemento que se llama `corrida`: sin fecha y
 *  sin identificador. Es exactamente lo que este archivo tiene prohibido y
 *  por la misma razón que las dos frases derivadas de más abajo: estas
 *  cifras ya cambiaron dos veces en un día, y una etiqueta escrita en prosa
 *  envejece sin que nada se ponga rojo.
 *
 *  El TEXTO lo arma el servidor, igual que el rótulo. Viaja pegado a
 *  `/api/categorias`, que el arranque ya pedía, así que el encabezado no
 *  cuesta un segundo round-trip delante de la primera pantalla.
 *
 *  Sin dato el encabezado se OCULTA en vez de quedar con el guión de la
 *  plantilla: un hueco con forma de encabezado se lee como «todavía está
 *  cargando», que es decir algo falso. */
function pintarCorrida(c) {
  const n = $("#corrida");
  const texto = c && c.texto;
  n.textContent = texto || "";
  n.hidden = !texto;
}

/** Con qué matcher y con qué escenario de pesos está midiendo este panel.
 *
 *  **Por qué está en pantalla**. Las tres variables que fijan
 *  qué se está midiendo —corrida, matcher y pesos— van fijadas en la
 *  configuración de despliegue versionada **y** visibles acá. Fijar impide
 *  que un despliegue salga apuntando a una medición distinta de la que
 *  alguien cree; mostrar permite DETECTAR que igual pasó —una variable
 *  puesta a mano, un rollback a una revisión vieja, un cambio desde la
 *  consola—. Una sola de las dos deja un hueco: la primera no avisa cuando
 *  se la saltan, la segunda no evita nada.
 *
 *  Por eso este front no compone ni un carácter del valor: lo recibe del
 *  servidor, que lo lee del store EFECTIVO. El día que alguien escriba acá
 *  la versión «que corresponde», el rótulo pasa a mostrar lo que el código
 *  cree en vez de lo que el servicio hace, y deja de detectar justo en el
 *  caso para el que existe.
 *
 *  `breve` es lo que entra en el encabezado; `valor` es el identificador
 *  entero y va SIEMPRE, en el `title` y en `data-valor`. Truncar sin dejar
 *  salida al valor completo convierte el rótulo en un adorno: diría que hay
 *  una versión sin dejar comprobar cuál.
 *
 *  Sin campos el bloque se OCULTA, por lo mismo que el encabezado de
 *  corrida: un hueco con forma de identificador se lee como «esto es la
 *  versión». */
/** El chip del veredicto de la invariante que sostiene el resaltado.
 *
 *  **El front no compone ni una palabra del rótulo, y menos una cifra.**
 *  El texto lo deriva el servidor (`vistas.veredicto_del_offset`) de la
 *  MISMA fila que midió, por la misma razón que el chip de resaltado
 *  omitido: dos sitios componiendo la misma frase es cómo el rótulo
 *  termina afirmando algo distinto de lo que se comprobó. Acá se decide
 *  únicamente si el chip va en tono de aviso o neutro, y eso sale del
 *  booleano que viajó al lado del texto.
 *
 *  **Por qué el alcance va al `title` y al `aria-label`.** El chip afirma
 *  una propiedad concreta —que cada `pos_char` cae sobre su propia
 *  mención— y ninguna otra. Sin el alcance a mano, un chip tranquilo se
 *  lee como «el panel está bien», que es más ancho que lo que se midió.
 *
 *  Sin veredicto el bloque se OCULTA: un chip vacío en la cabecera se lee
 *  como «verificado». */
function pintarVeredicto(v) {
  const n = $("#veredicto");
  if (!n) return;
  n.replaceChildren();
  n.hidden = !v || !v.texto;
  if (n.hidden) return;
  const c = el("span", "chip" + (v.ok ? "" : " aviso"), v.texto);
  c.title = v.detalle;
  c.setAttribute("aria-label", v.texto + ". " + v.detalle);
  n.append(c);
}


function pintarMedicion(m) {
  const n = $("#medicion");
  n.replaceChildren();
  const campos = (m && m.campos) || [];
  n.hidden = campos.length === 0;
  campos.forEach((c, i) => {
    /* Los separadores llevan espacios de VERDAD y no un `gap` de CSS. El
     * encabezado se copia y se pega —en un ticket, en un mensaje, al lado
     * de lo que dice `despliegue/service.panel.yaml`— y un `gap` deja el texto pegado
     * al copiarlo: `matcheralias-v4+u-…·pesosD`. Un identificador que se
     * pega mal es un identificador que no se puede comparar. */
    if (i) n.append(el("span", "sep", " \u00b7 "));
    const campo = el("span", "campo");
    campo.append(el("span", "rotulo-campo", c.rotulo), " ");
    /* `literal` es «esto no es un identificador»: hoy lo lleva el
     * `sin revisar` de supresiones, que no se compara carácter a carácter
     * contra nada. Sin la clase se pintaría en monoespaciado al lado del
     * matcher y se leería como una versión que se llama así. */
    const v = el("code", "valor-campo" + (c.abreviado ? " abreviado" : "")
                 + (c.literal ? " literal" : ""),
                 c.breve || c.valor);
    /* El valor entero, a un hover y en el DOM. `aria-label` porque el
     * `title` no existe para quien escucha la página.
     *
     * `detalle` lo compone el SERVIDOR, igual que el chip del veredicto:
     * dice qué afirma el rótulo y qué NO. Dos sitios redactando la misma
     * frase es como termina afirmando algo distinto de lo que se midió. */
    v.title = c.detalle ? c.valor + ". " + c.detalle : c.valor;
    v.setAttribute(
      "aria-label",
      c.rotulo + " " + c.valor + (c.detalle ? ". " + c.detalle : ""));
    v.dataset.valor = c.valor;
    campo.append(v);
    n.append(campo);
  });
}


/* ── Vista 1 · Los rubros ───────────────────────────────────────────────
 *
 * La pantalla inicial es la lista de rubros (`rubros.js`), y `#/categoria/X`
 * es el desglose de un rubro: sus marcas en tres rankings. Las dos salen de
 * `/api/categorias/orden`, que trae los tres puntajes de cada marca de cada
 * rubro listado. Los logos del desglose salen de `/api/categoria/X`, que es
 * la que los trae.
 *
 * La lista no muestra cifras crudas de un rubro al lado de las de otro: el
 * puntaje no es comparable entre rubros. Las cifras viven en el desglose,
 * donde todas las marcas son del mismo rubro.
 */

/* Los rubros pedidos de antemano por `cargarElPanel`. Es una promesa que
 * NUNCA falla: sin respuesta buena vale `null`, y quien los necesita vuelve
 * a pedirlos por el camino de siempre. */
let GRILLA_PREVIA = null;

/** Empieza a pedir los rubros sin esperar a nadie. Sin tocar la sesión: un
 *  401 o un fallo no hacen nada acá, los resuelve `pedir` cuando alguien los
 *  necesita de verdad. */
function precargarGrilla() {
  GRILLA_PREVIA = pedirCrudo("/api/categorias/orden", MODO_PUBLICO ? {} : {
    headers: { Authorization: `Bearer ${TOKEN}` },
  }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
}

/** Los rubros: los que ya venían en camino o, si no llegaron bien, nuevos. */
async function pedirGrilla() {
  const previa = GRILLA_PREVIA;
  GRILLA_PREVIA = null;
  if (previa) {
    const d = await previa;
    if (d) return d;
  }
  return pedir("/api/categorias/orden");
}

/** ¿Está la página de rubros cargada? Sin `rubros.js` la lista no se puede
 *  dibujar, y el desglose cae a la lista simple de marcas del rubro. */
const HAY_RUBROS = () => typeof window.Rubros === "object" && window.Rubros !== null;

/** La lista de rubros. Con `cid`, el desglose de ese rubro. */
async function verGrilla(cid) {
  if (cid) return verCategoriaSinTarjeta(cid);
  publicar({ vista: "grilla", categoria: null, brand_id: null, plataforma: null });
  const v = $("#vista");
  migas([{ t: "Rubros" }]);
  v.replaceChildren(el("p", "cargando", "Cargando…"));
  /* Sin la lista, la pantalla lo dice y el resto del panel sigue andando:
   * las fichas y los rubros se abren igual por su enlace. */
  /* Los permisos de publicación se piden a la vez que la grilla. */
  const enCamino = accionesDePublicacion();
  if (!GRILLA) GRILLA = await pedirGrilla().catch((err) => { console.error("[rubros]", err); return null; });
  const acciones = await enCamino;
  /* Otra navegación pudo pasar mientras se esperaba: no se pisa. */
  if (ruta.vista !== "grilla") return;
  if (!GRILLA || !HAY_RUBROS()) {
    v.replaceChildren(el("p", "vacio", "No se pudo cargar la lista de rubros. Recarga la página."));
    return;
  }
  window.Rubros.pintar(v, GRILLA, (c) => verCategoria(c), acciones);
  contarVista("/panel", "Rubros");
}

/* ── Candidatos a publicar (solo panel interno, solo Administración) ──────
 *
 * `/api/rubros/publicacion` dice si la cuenta puede editar. Si puede, la
 * grilla recibe las acciones: marcar o quitar un candidato, pedir el paso a
 * producción (o quitar un rubro publicado), seguir la solicitud, y
 * confirmarla o descartarla. Si no (o si falla la consulta), la grilla no
 * muestra ningún botón. El servidor rechaza a quien no es de Administración
 * de todos modos. */
let PUBLICACION = null;
async function accionesDePublicacion() {
  if (!MODO_INTERNO) return null;
  if (!PUBLICACION) PUBLICACION = await pedir("/api/rubros/publicacion").catch(() => null);
  if (!PUBLICACION || PUBLICACION.puede_editar !== true) return null;
  const enviar = async (ruta, cuerpo) => {
    const r = await pedirCrudo(ruta, {
      method: "POST",
      headers: { Authorization: `Bearer ${TOKEN}`, "Content-Type": "application/json" },
      body: JSON.stringify(cuerpo || {}),
    });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error((d && d.error && d.error.message) || `No se pudo guardar (${r.status}).`);
    return d;
  };
  const sol = (sid) => `/api/rubros/solicitudes/${encodeURIComponent(sid)}`;
  return {
    alternar: (cid, candidato) => enviar(`/api/rubros/candidatos/${encodeURIComponent(cid)}`, { candidato }),
    solicitar: () => enviar("/api/rubros/solicitudes-de-publicacion"),
    despublicar: (cid) => enviar(`/api/rubros/despublicaciones/${encodeURIComponent(cid)}`),
    ver: (sid) => pedir(sol(sid)),
    confirmar: (sid, huella) => enviar(`${sol(sid)}/confirmar`, { huella }),
    descartar: (sid) => enviar(`${sol(sid)}/descartar`),
    /* La solicitud en curso al cargar la página (para retomarla). */
    viva: PUBLICACION.solicitud_viva || null,
    /* Sin un latido reciente del promotor no se ofrece pasar a producción. */
    promotorActivo: PUBLICACION.promotor_activo === true,
    /* Cuánto se espera una solicitud que no avanza (lo dice el servidor). */
    topeMs: 1000 * (Number(PUBLICACION.tope_espera_segundos) || 1200),
    /* Al terminar una publicación, la grilla se vuelve a pedir. */
    recargar: () => { PUBLICACION = null; GRILLA = null; window.location.reload(); },
  };
}

/** `#/categoria/X`: el desglose del rubro X. */
async function verCategoria(cid) {
  return verCategoriaSinTarjeta(cid);
}

/** Cada vista nueva parte desde arriba de la página. */
function alInicio() {
  try {
    if (document.scrollingElement) document.scrollingElement.scrollTop = 0;
    window.scrollTo(0, 0);
  } catch { /* sin desplazamiento: no es un error */ }
}

/** El desglose de un rubro. Quien dice si se publica es el servidor: un
 *  rubro no listado es `not_found`, que llega a `pintarRuta`. Si la lista no
 *  llegó, cae a la lista simple de sus marcas. */
async function verCategoriaSinTarjeta(cid) {
  publicar({ vista: "categoria", categoria: cid, brand_id: null, plataforma: null });
  const v = $("#vista");
  v.replaceChildren(el("p", "cargando", "Cargando…"));
  const d = await pedir(`/api/categoria/${encodeURIComponent(cid)}`);
  if (!GRILLA) GRILLA = await pedirGrilla().catch(() => null);
  /* Si la lista que se tiene no trae el rubro, se pide solo, con la misma
   * forma. La lista (`GRILLA`) no se toca. */
  let datos = GRILLA;
  const en = (g) => !!(g && (g.categorias || []).some((c) => c.category_id === cid));
  if (!en(datos) && HAY_RUBROS()) {
    const solo = await pedir(`/api/categorias/orden?categoria=${encodeURIComponent(cid)}`).catch(() => null);
    if (en(solo)) datos = solo;
  }
  if (ruta.vista !== "categoria" || ruta.categoria !== cid) return;
  migas([{ t: "Rubros", ir: () => verGrilla(null) }, { t: d.categoria.nombre }]);
  contarVista(`/panel/rubro/${encodeURIComponent(cid)}`, d.categoria.nombre, cid);
  const porMarca = new Map(d.bandas.flatMap((b) => b.marcas).map((m) => [m.brand_id, m]));
  const desglose = datos && HAY_RUBROS()
    ? window.Rubros.desglose(datos, cid,
        (m) => { const r = porMarca.get(m.brand_id); return r && r.logo ? cuadroMarca(r.logo, r.nombre) : null; },
        (bid) => { const r = porMarca.get(bid); return verMarca(bid, r && r.en_varias_categorias ? cid : null); },
        () => verGrilla(null))
    : null;
  if (desglose) {
    v.replaceChildren(desglose);
    return;
  }
  const t = el("section", "tarjeta");
  const cab = el("header", "dorso-cabecera");
  const tit = el("div");
  tit.append(el("h2", null, d.categoria.nombre));
  if (d.cabecera) tit.append(el("p", "sub", d.cabecera));
  cab.append(tit);
  const volver = el("button", "volver", "← Volver a todos los rubros");
  volver.type = "button";
  volver.onclick = () => verGrilla(null);
  cab.append(volver);
  t.append(cab);
  const barras = el("div", "barras");
  d.bandas.forEach((b) => b.marcas.forEach((m) => barras.append(filaMarca(m))));
  t.append(barras);
  v.replaceChildren(t);
}

/** ¿El sistema pidió que no haya movimiento? Para lo que el CSS no alcanza
 *  y para que la decisión se lea de un solo sitio. */
/** El nombre del panel, como lo puso el servidor en la cabecera. */
const NOMBRE_DEL_PANEL = () => {
  const n = document.querySelector("#sia-logo .sia-nombre");
  return (n && n.textContent.trim()) || "";
};

const SIN_MOVIMIENTO = () =>
  window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function filaMarca(m) {
  const f = el("button", "fila");
  /* La categoría viaja solo si la marca está en más de una: desde esta
   * lista se quiere SU ficha en ESTA categoría. */
  f.onclick = () => verMarca(m.brand_id,
    m.en_varias_categorias ? m.category_id : null);
  f.append(cuadroMarca(m.logo, m.nombre));

  const id = el("div");
  const linea = el("div");
  linea.append(el("span", "nombre", m.nombre));
  if (m.posicion.hay_empate && m.posicion.texto_empate) {
    /* «empatada con 1» no decía con 1 QUÉ. El sustantivo y su concordancia
     * salen del dato, en el servidor, igual que la explicación. */
    const e = el("span", "chip empate", m.posicion.texto_empate);
    if (m.posicion.detalle_empate) e.title = m.posicion.detalle_empate;
    linea.append(" "); linea.append(e);
  }
  id.append(linea);
  /* La categoría NO se repite debajo de cada fila. Antes se decidía con un
   * `conCategoria` porque el ranking unificado mezclaba las 55 y había que
   * distinguirlas; ahora cada lista vive en el dorso de la tarjeta de SU
   * categoría, que la nombra en el encabezado. Repetirla 18 veces debajo
   * sería la misma palabra 18 veces.
   *
   * El parámetro se fue con el uso: una bandera que hoy es siempre falsa es
   * una rama que nadie prueba y que el próximo cambio deja mal. */
  f.append(id);

  const bc = el("div", "barra-celda");
  const barra = el("div", "barra");
  const i = el("i");
  i.style.width = `${Math.max(Number(m.puntaje.valor) || 0, 0)}%`;
  if (m.puntaje.cero_medido) i.style.background = "var(--cero)";
  barra.append(i);
  bc.append(barra);
  f.append(bc);

  f.append(celdaPuntaje(m.puntaje));

  /* El percentil NUNCA se muestra sin el puntaje absoluto al lado: la
   * correlación entre los dos es 0,696, y Explora es 1ª de 6 con percentil
   * 91,7 y puntaje 35,0 mientras Mutual de Seguridad es 2ª de 3 con
   * percentil 50,0 y puntaje 79,8. */
  /* `pct 96,9` era una abreviatura de una palabra que además no se explica
   * sola, y escondía su base: el percentil se calcula sobre las marcas de
   * SU categoría, que en varias son tres. Las dos cosas las dice ahora el
   * servidor, que es quien tiene el tamaño de la categoría al lado. */
  const p = el("div", "puesto");
  p.append(el("div", null, m.posicion.texto));
  p.append(el("div", "donde", m.percentil.texto || ""));
  p.title = [m.posicion.detalle, m.percentil.detalle].filter(Boolean).join(" ");
  f.append(p);
  return f;
}

/* ── Vista 2 · La ficha de categoría ────────────────────────────────────
 *
 * Ya no existe como pantalla aparte: es el DORSO de su tarjeta, y
 * `#/categoria/X` es esa tarjeta dada vuelta. La numeración conserva el
 * hueco a propósito — las otras dos vistas no se renumeran por esto, y un
 * «Vista 2» que de pronto fuera la ficha de marca haría que cada referencia
 * escrita en este repo apuntara a otra cosa.
 */

/* ── Vista 3 · Ficha de marca ─────────────────────────────────────────────
 *
 * La ficha es una columna de secciones: cabecera, índice (tres relojes),
 * fuentes citadas, lo que dicen las IA y, solo para la organización, la zona privada.
 *
 * **Cómo está organizada.** `verMarca` pide los datos y los pasa por
 * `datosDeFicha`, que es el ÚNICO sitio que conoce la forma del payload del
 * servidor; todo lo demás dibuja un modelo de vista ya normalizado
 * (`vis`, `conf`, `rec`). Si el servidor cambia de forma, cambia ese
 * adaptador y nada más.
 *
 * **Dos marcas de referencia en cada dimensión.** Cada reloj lleva un
 * marcador con el promedio de la categoría; el radar de Visibilidad lleva
 * una segunda serie con ese promedio en cada plataforma, y las barras de
 * Confiabilidad y Recomendación una marca por plataforma. Todas se rotulan
 * en pantalla («Promedio de la categoría») y en su ayuda emergente con la
 * cifra: ninguna se lee a ojo.
 *
 * **Se dibuja con nodos, sin `innerHTML`.** Los nombres de marca vienen del
 * universo y no se confían a ciegas; el único HTML que entra es el de la
 * respuesta completa, que renderiza `markdown.py`.
 */

const FORMATO = "es-CL";
const MENOS = "−";
const fmt = (v, d = 1) => Number(v).toLocaleString(FORMATO, { minimumFractionDigits: d, maximumFractionDigits: d });
/** Las décimas que se VEN de un puntaje: se leen de la propia salida de `fmt`,
 *  así cifra y resta comparten UNA regla de redondeo (`Math.round(x * 10)`
 *  difiere de `toLocaleString` en los .x5 negativos). */
const decimasVisibles = (v) => Math.round(Number(fmt(v).replace(/\./g, "").replace(",", ".")) * 10);
/** La diferencia entre dos puntajes como la resta de las cifras que se ven. */
const difVisible = (a, b) => (decimasVisibles(a) - decimasVisibles(b)) / 10;
/** Con signo según lo que se ve: un valor que se lee 0,0 no lleva signo. */
const conSigno = (v) => {
  const d = decimasVisibles(v);
  return (d > 0 ? "+" : d < 0 ? MENOS : "") + fmt(Math.abs(v));
};
const pct = (v) => `${fmt(v)} %`;
const entero = (n) => Number(n).toLocaleString(FORMATO);
const contar = (n, singular, plural_) => `${entero(n)} ${n === 1 ? singular : plural_}`;
const enLista = (xs) => (xs.length <= 1 ? xs.join("") : `${xs.slice(0, -1).join(", ")} y ${xs[xs.length - 1]}`);
const acotar = (v, a, b) => Math.max(a, Math.min(b, v));
/* Globos de datos con toque: al levantar el dedo el puntero «sale» y el globo
 * se cerraba al instante. Con toque el globo se queda hasta que se toque otra
 * cosa (`dentro` dice qué toques lo mantienen). */
const ES_TOQUE = (e) => !!e && (e.pointerType === "touch" || e.pointerType === "pen");
function alTocarFuera(raiz, dentro, cerrar) {
  if (typeof document.addEventListener !== "function") return;
  const f = (e) => {
    if (!raiz.isConnected) { document.removeEventListener("pointerdown", f, true); return; }
    if (e.target.closest && e.target.closest(".franja-globo")) return;
    if (dentro(e.target)) return;
    cerrar();
  };
  document.addEventListener("pointerdown", f, true);
}
/* Sin mouse (teléfono, tableta): los textos de ayuda hablan de tocar. */
const SIN_MOUSE = () => !!(window.matchMedia && window.matchMedia("(hover: none)").matches);
const mayuscula = (s) => (s ? s.charAt(0).toUpperCase() + s.slice(1) : s);

/** Un nodo con clase y contenido. Los hijos pueden ser texto, nodos, listas
 *  anidadas o `null`/`false` (se saltan): así una condición no obliga a
 *  armar el nodo en dos pasos. */
function nodo(tag, clase, ...hijos) {
  const n = document.createElement(tag);
  if (clase) n.className = clase;
  poner(n, hijos);
  return n;
}
function poner(n, hijos) {
  hijos.forEach((x) => {
    if (x === null || x === undefined || x === false) return;
    if (Array.isArray(x)) poner(n, x);
    else n.append(typeof x === "object" ? x : String(x));
  });
  return n;
}
/** Un nodo SVG con atributos, clase y contenido. */
function nodoSvg(tag, attrs, clase, ...hijos) {
  const n = svgEl(tag, attrs, clase);
  poner(n, hijos);
  return n;
}
/** La ayuda emergente de un elemento. La dibuja un único globo para toda la
 *  pantalla (`montarGlobo`): sirve al puntero y al dedo, y el mismo texto
 *  viaja a `aria-label` cuando el elemento no tiene otro rótulo. */
function conAyuda(n, texto) {
  if (texto) n.dataset.tip = texto;
  return n;
}
const boton = (clase, texto, alHacer) => {
  const b = nodo("button", clase, texto);
  b.type = "button";
  b.onclick = alHacer;
  return b;
};

/* ── Las escalas de color ─────────────────────────────────────────────────
 *
 * Visibilidad: de casi blanco (0) a azul (100). Confiabilidad y
 * Recomendación: de rojo (−100) a gris (0) y verde (100). La mezcla la hace
 * el navegador con los tokens del tema, así que sigue al modo oscuro. */
function colorDe(v, signo) {
  if (v === null || v === undefined) return "var(--pista-medidor)";
  if (!signo) return `color-mix(in oklab, var(--vis-100) ${acotar(v, 0, 100).toFixed(1)}%, var(--vis-0))`;
  return `color-mix(in oklab, var(${v < 0 ? "--div-neg" : "--div-pos"}) ${acotar(Math.abs(v), 0, 100).toFixed(1)}%, var(--div-0))`;
}
const leyendaEscala = (signo) => (signo
  ? `El color va de rojo (${MENOS}100) a gris (0) y verde (+100).`
  : "El color va de blanco (0) a azul (100).");
const ROTULO_PROMEDIO = "Promedio del rubro";
const ROTULO_CARTERA = "Promedio de tu selección";
const rotuloDe = (p) => (p && p.rotulo) || ROTULO_PROMEDIO;
const textoPromedio = (v, signo, rotulo = ROTULO_PROMEDIO) => `${rotulo}: ${signo ? conSigno(v) : fmt(v)}`;
const cifraDe = (v, signo) => (v === null || v === undefined ? "—" : signo ? conSigno(v) : fmt(v));
const hayPromedio = (p) => !!p && p.puntaje !== null && p.puntaje !== undefined;

/* ── El movimiento de los gráficos ───────────────────────────────────────
 *
 * Cada serie que se mueve se declara con `enMovimiento(nodo, clave, valor,
 * pintar, entrada, fin)`: `pintar(nodo, v)` la dibuja en el valor `v`, y
 * `enMovimiento` la deja dibujada en su valor final, así que sin movimiento
 * (`prefers-reduced-motion` o un navegador sin cuadros) la pantalla es la
 * final desde el primer momento y con el mismo código. Al repintar,
 * `medirMovimiento` lee lo que se ve ANTES de reemplazar los nodos y
 * `moverDesde` lleva cada serie nueva desde ese valor (por su `clave`) al
 * suyo; sin valor anterior entra desde `entrada` o, si no la tiene, aparece
 * en su sitio. Al terminar se vuelve a pintar el valor final exacto (`fin`, si
 * la serie lo trae: la cifra del reloj termina en su texto). Una sola vuelta
 * de cuadros para toda la ficha; un nodo que ya salió de la pantalla se
 * suelta, así que los cambios seguidos no dejan nada colgado. Mientras algo
 * se mueve, `<html data-moviendo>`. Duración y curva: las de la cartera. */
const DURACION_DEL_MOVIMIENTO = 600;
const CURVA_DEL_MOVIMIENTO = [0.2, 0.7, 0.2, 1];
/** `cubic-bezier(.2, .7, .2, 1)`, la curva de las transiciones de la cartera. */
function curvaSuave(t) {
  const [x1, y1, x2, y2] = CURVA_DEL_MOVIMIENTO;
  const b = (a1, a2, s) => 3 * (1 - s) * (1 - s) * s * a1 + 3 * (1 - s) * s * s * a2 + s * s * s;
  let lo = 0, hi = 1, s = t;
  for (let k = 0; k < 24; k++) {
    s = (lo + hi) / 2;
    if (b(x1, x2, s) < t) lo = s; else hi = s;
  }
  return b(y1, y2, s);
}
const MOVIENDO = new Map();
let CUADRO_EN_CURSO = 0;
const hayCuadros = () => typeof requestAnimationFrame === "function";

function terminarMovimiento(n) {
  const m = n._mov;
  delete m.actual;
  if (m.fin) m.fin(n); else m.pintar(n, m.valor);
}

/** Declara una serie que se mueve y la deja pintada en su valor final. */
function enMovimiento(n, clave, valor, pintar, entrada, fin) {
  n.dataset.mueve = clave;
  n._mov = { valor, pintar, entrada, fin };
  terminarMovimiento(n);
  return n;
}

/** Lo que se ve de cada serie bajo `raiz`, por clave: si una se estaba
 *  moviendo, el valor en que va. */
function medirMovimiento(raiz) {
  const previo = new Map();
  if (!raiz || !raiz.querySelectorAll) return previo;
  raiz.querySelectorAll("[data-mueve]").forEach((n) => {
    if (n._mov) previo.set(n.dataset.mueve, n._mov.actual !== undefined ? n._mov.actual : n._mov.valor);
  });
  return previo;
}

const mismaForma = (a, b) => (Array.isArray(a) ? Array.isArray(b) && a.length === b.length : typeof a === "number" && typeof b === "number");
const igualA = (a, b) => (Array.isArray(a) ? a.every((x, i) => x === b[i]) : a === b);
const mezclar = (a, b, e) => (Array.isArray(a) ? a.map((x, i) => x + (b[i] - x) * e) : a + (b - a) * e);

function marcarMovimiento(on) {
  const h = document.documentElement;
  if (!h || !h.dataset) return;
  if (on) h.dataset.moviendo = "1"; else delete h.dataset.moviendo;
}

/** Las series de la marca comparada (reloj, su rótulo, barras por
 *  plataforma y radar) entran y cambian más lento que el resto: el ojo sigue
 *  primero a la marca de la ficha y después ve llegar a la otra. */
const DURACION_DE_LA_COMPARADA = 2000;
const esSerieComparada = (clave) => /\|comparada$/.test(clave) || clave === "radar|arana-comparada";
/** Si no es cero, la duración de todo lo que mueve `moverDesde` en esa
 *  llamada: el filtro de fuentes se mueve en 2 s. */
let DURACION_FORZADA = 0;
const DURACION_DEL_FILTRO = 2000;
/** Lleva las series de `raiz` desde `previo` (o su entrada) a su valor. */
function moverDesde(raiz, previo) {
  if (!raiz || !raiz.querySelectorAll || SIN_MOVIMIENTO() || !hayCuadros()) return;
  raiz.querySelectorAll("[data-mueve]").forEach((n) => {
    const m = n._mov;
    if (!m) return;
    const desde = previo && previo.has(n.dataset.mueve) ? previo.get(n.dataset.mueve) : m.entrada;
    if (desde === undefined || desde === null || !mismaForma(desde, m.valor) || igualA(desde, m.valor)) return;
    m.pintar(n, desde);
    m.actual = desde;
    MOVIENDO.set(n, { desde, t0: null, dur: DURACION_FORZADA || (esSerieComparada(n.dataset.mueve) ? DURACION_DE_LA_COMPARADA : DURACION_DEL_MOVIMIENTO) });
  });
  if (MOVIENDO.size && !CUADRO_EN_CURSO) {
    marcarMovimiento(true);
    CUADRO_EN_CURSO = requestAnimationFrame(cuadroDeMovimiento);
  }
}

function cuadroDeMovimiento(ts) {
  CUADRO_EN_CURSO = 0;
  MOVIENDO.forEach((x, n) => {
    if (!n.isConnected) { MOVIENDO.delete(n); return; }
    if (x.t0 === null) x.t0 = ts;
    const t = (ts - x.t0) / (x.dur || DURACION_DEL_MOVIMIENTO);
    if (t >= 1) { MOVIENDO.delete(n); terminarMovimiento(n); return; }
    const v = mezclar(x.desde, n._mov.valor, curvaSuave(t));
    n._mov.pintar(n, v);
    n._mov.actual = v;
  });
  if (MOVIENDO.size) CUADRO_EN_CURSO = requestAnimationFrame(cuadroDeMovimiento);
  else quizasQuieto();
}

/** La bandera se quita cuando nada se mueve: ni series, ni el cruce del tema,
 *  ni una sección que entra o sale. */
let SECCIONES_EN_MOVIMIENTO = 0;
function quizasQuieto() {
  if (!MOVIENDO.size && !FIN_DEL_CAMBIO_DE_TEMA && !SECCIONES_EN_MOVIMIENTO) marcarMovimiento(false);
}

/** Muestra u oculta una sección entera con el mismo movimiento: su alto y su
 *  opacidad van de uno a otro y al final queda `hidden` (el dato sigue en la
 *  página: volver a mostrarla no pide nada). Sin movimiento, o con
 *  `animar = false`, el cambio es inmediato. */
function mostrarSeccion(n, mostrar, animar = true) {
  if (!n) return;
  if (n._salida) { const a = n._salida; n._salida = null; a.cancel(); }
  const conMov = () => animar && n.isConnected && !SIN_MOVIMIENTO() && typeof n.animate === "function";
  const mover = (desde, hasta) => {
    const a = n.animate([{ opacity: desde ? 1 : 0, height: `${desde}px`, overflow: "hidden" },
      { opacity: hasta ? 1 : 0, height: `${hasta}px`, overflow: "hidden" }],
    { duration: DURACION_DEL_MOVIMIENTO, easing: `cubic-bezier(${CURVA_DEL_MOVIMIENTO.join(", ")})`, fill: "forwards" });
    SECCIONES_EN_MOVIMIENTO += 1;
    marcarMovimiento(true);
    let listo = false;
    const fin = () => { if (!listo) { listo = true; SECCIONES_EN_MOVIMIENTO -= 1; quizasQuieto(); } };
    a.addEventListener("cancel", fin);
    return { a, fin };
  };
  if (mostrar) {
    if (!n.hidden) return;
    n.hidden = false;
    if (!conMov()) return;
    const { a, fin } = mover(0, n.getBoundingClientRect().height);
    a.addEventListener("finish", () => { a.cancel(); fin(); });
    return;
  }
  if (n.hidden) return;
  if (!conMov()) { n.hidden = true; return; }
  const { a, fin } = mover(n.getBoundingClientRect().height, 0);
  n._salida = a;
  a.addEventListener("finish", () => {
    if (n._salida === a) { n._salida = null; n.hidden = true; }
    a.cancel();
    fin();
  });
}

/* ── Mientras se compara, solo lo que compara ──
 *
 * Con una marca comparada (o una cartera) se oculta lo que muestra datos de
 * la marca de la ficha sin la comparada: `soloDeLaMarca` lo marca. Al quitar
 * la comparación vuelve, sin pedir nada. */
function soloDeLaMarca(n) {
  if (n && n.dataset) n.dataset.soloMarca = "1";
  return n;
}
function alternarSoloDeLaMarca(raiz, comparando, animar) {
  if (!raiz || !raiz.querySelectorAll) return;
  raiz.querySelectorAll("[data-solo-marca]").forEach((n) => mostrarSeccion(n, !comparando, animar));
}

/** Al cambiar de tema, los colores pasan de uno a otro en vez de saltar
 *  (`html.cambiando-tema`, en `styles.css`). */
const DURACION_DEL_CAMBIO_DE_TEMA = 300;
let FIN_DEL_CAMBIO_DE_TEMA = 0;
function cruzarTema() {
  const h = document.documentElement;
  if (!h || !h.classList || SIN_MOVIMIENTO()) return;
  h.classList.add("cambiando-tema");
  marcarMovimiento(true);
  clearTimeout(FIN_DEL_CAMBIO_DE_TEMA);
  FIN_DEL_CAMBIO_DE_TEMA = setTimeout(() => {
    FIN_DEL_CAMBIO_DE_TEMA = 0;
    h.classList.remove("cambiando-tema");
    quizasQuieto();
  }, DURACION_DEL_CAMBIO_DE_TEMA + 50);
}

/** Un logo en el tamaño de la cabecera de la ficha o en el de una fila. */
function logoDeFicha(logo, nombre, tam) {
  const c = nodo("span", `f-logo ${tam || ""}`);
  c.append(cuadroMarca(logo, nombre));
  return c;
}

/** Una marca dentro de un chip: su logo o, si no tiene imagen (o la imagen no
 *  carga), su nombre. Nunca los dos: casi todos los logos son el nombre
 *  escrito, y juntos se leen dos veces. El nombre va igual en el texto
 *  alternativo de la imagen y en la ayuda al pasar el puntero. */
function marcaEnChip(logo, nombre) {
  const soloNombre = () => nodo("span", "nom", nombre);
  if (!logo || !logo.archivo) return soloNombre();
  const c = nodo("span", "f-logo chip");
  c.title = nombre;
  c.append(cuadroMarca(logo, nombre, () => c.replaceWith(soloNombre())));
  return c;
}

/* ── El adaptador de datos ────────────────────────────────────────────────
 *
 * Lo que el servidor manda se vuelve el modelo que dibujan las tarjetas.
 * Una superficie se llama `plataforma` en la Visibilidad y puede llamarse
 * `id` en las demás dimensiones: se acepta cualquiera de las dos. */
const idDe = (x) => (x.plataforma !== undefined ? x.plataforma : x.id);

function superficieDeFicha(s) {
  return {
    id: idDe(s), nombre: s.nombre || idDe(s), puntaje: s.puntaje,
    presencia: s.presencia, peso: s.peso, peso_texto: s.peso_texto || null,
    sin_aparecer: !!s.prominencia_no_aplica,
  };
}
function promedioDeFicha(p, rotulo = ROTULO_PROMEDIO) {
  if (!p || p.puntaje === null || p.puntaje === undefined) return null;
  /* El promedio de una categoría de una sola marca es la propia marca: no
   * dice nada contra qué leerla, así que no se dibuja. */
  if (p.marcas !== null && p.marcas !== undefined && p.marcas < 2) return null;
  return {
    puntaje: p.puntaje, marcas: p.marcas, rotulo,
    superficies: (p.superficies || []).map((s) => ({ id: idDe(s), nombre: s.nombre, puntaje: s.puntaje })),
  };
}
function rankingDeFicha(r) {
  if (!r || !r.length) return null;
  return r.map((m) => ({ id: m.id !== undefined ? m.id : m.brand_id, nombre: m.nombre, puntaje: m.puntaje, puesto: m.puesto }));
}

/** El modelo de una dimensión con signo (Confiabilidad o Recomendación). */
function dimensionConSigno(c, promedio) {
  if (!c) return null;
  return {
    sin_dato: !!c.sin_dato, puntaje: c.valor !== undefined ? c.valor : c.puntaje,
    texto: c.texto, frase: c.frase, ayuda: c.ayuda,
    posicion: c.posicion || null, presencia: c.presencia,
    superficies: (c.superficies || []).map(superficieDeFicha),
    ranking: rankingDeFicha(c.ranking), promedio: promedioDeFicha(promedio),
    conteo: c.conteo || null,
  };
}

/** `d` es `GET /api/marca/{id}`. */
function datosDeFicha(d) {
  const prom = d.promedio_categoria || {};
  const vis = {
    sin_dato: !!d.puntaje.sin_dato, cero_medido: !!d.puntaje.cero_medido,
    puntaje: d.puntaje.valor, respuestas: d.puntaje.respuestas,
    posicion: d.posicion, presencia: d.presencia,
    prominencia: d.prominencia_no_aplica ? null : d.prominencia,
    superficies: (d.superficies || []).map(superficieDeFicha),
    ranking: rankingDeFicha(d.ranking),
    promedio: promedioDeFicha(prom.visibilidad),
  };
  return {
    vis, conf: dimensionConSigno(d.confiabilidad, prom.confiabilidad),
    rec: dimensionConSigno(d.recomendacion, prom.recomendacion),
  };
}

/* ── El puesto: nunca un ordinal falso ──
 *
 * Las dos frases las escribe el servidor (`posicion`): lo que se elige
 * acá es cuál va, no cómo se dice. */
function puestoDeFicha(pos) {
  if (!pos || !pos.texto) return null;
  /* Como medallero: 1º, 2º y 3º sobre un laurel; del 4º en adelante, la
   * misma pieza sin laurel. Al lado, «de N marcas» y el empate si lo hay. */
  if (Number.isInteger(pos.puesto) && Number.isInteger(pos.de) && pos.puesto > 0) {
    const k = pos.puesto, nivel = k <= 3 ? `m${k}` : "m-otro";
    const pieza = nodo("span", "cg-puesto", k <= 3 && HAY_RUBROS() ? window.Rubros.laurel() : null, nodo("b", null, `${k}º`));
    const medalla = nodo("span", `cg-medallero ${nivel}`, pieza);
    medalla.setAttribute("aria-hidden", "true");
    const empate = pos.hay_empate && pos.texto_empate ? pos.texto_empate : null;
    const fp = nodo("div", `f-puesto cg-con-medalla cg-nivel-${nivel}`, medalla,
      nodo("div", "cg-medallero-texto", nodo("span", "cg-medallero-de", pos.de_texto || `de ${contar(pos.de, "marca", "marcas")}`),
        empate ? nodo("span", "cg-medallero-empate", empate) : null));
    fp.setAttribute("role", "group");
    fp.setAttribute("aria-label", `Puesto ${k} ${pos.de_texto || `de ${pos.de}`} en su rubro${empate ? `, ${empate}` : ""}`);
    return fp;
  }
  /* Sin puesto (la marca no fue nombrada): la frase completa, que en la
   * cabecera del teléfono se parte en líneas en vez de empujar al título. */
  return nodo("div", "f-puesto cg-sin-puesto",
    nodo("b", null, pos.hay_empate && pos.texto_empate ? `${pos.texto} · ${pos.texto_empate}` : pos.texto),
    nodo("span", null, pos.hay_empate ? pos.detalle_empate : pos.detalle));
}

/* ── La franja de la categoría: la posición relativa ──
 *
 * Un anillo por marca, a la distancia de su puntaje sobre la escala; la marca
 * de la ficha va rellena, del color de su valor, y rotulada con una rayita
 * hasta su círculo (igual la comparada). No hay bandas ni márgenes: el puesto
 * sigue al puntaje. La escala parte en el tramo de las marcas (con un respiro)
 * y el dibujo vive en una pista con scroll nativo: el zoom (− ×N +, o
 * ⌘/Ctrl + rueda) lo ensancha y la pista lo recorre; ‹ · › salta de marca en
 * marca; el riel es un minimapa. En el teléfono los anillos que se tocan se
 * apilan hacia arriba. Todo con oyentes del elemento. */
/** Marcas redondas entre `a` y `b`, unas `n`: pasos de 1, 2 o 5 por una potencia de 10. */
function marcasRedondas(a, b, n) {
  const bruto = (b - a) / Math.max(1, n);
  const pot = 10 ** Math.floor(Math.log10(bruto));
  const r = bruto / pot;
  const paso = pot * (r >= Math.sqrt(50) ? 10 : r >= Math.sqrt(10) ? 5 : r >= Math.SQRT2 ? 2 : 1);
  const out = [];
  for (let k = Math.ceil(a / paso - 1e-9); k * paso <= b + 1e-9; k++) out.push(Number((k * paso).toFixed(10)));
  return out;
}
let FRANJAS_CREADAS = 0;
/** Geometría de la franja: números de dibujo, no medidas.
 *  `respiro`: el tramo inicial va de la primera a la última marca más
 *  `respiro.fraccion` del recorrido y `respiro.puntos`; nunca más angosto que
 *  `tramoMinimo` puntos. `zoomMaximo`: hasta cuánto se ensancha el dibujo.
 *  `pila`: cuántos anillos se apilan como mucho en el teléfono. */
const FRANJA = { respiro: { fraccion: 0.06, puntos: 3 }, tramoMinimo: 10, zoomMaximo: 12, pasoDelBoton: 1.7,
  pila: 6, anchoMinimo: 120, anchoAbsurdo: 1600, zoomDelTelefono: 2.4, pxPorMarcaDelEje: 55 };
/** El zoom con que parte la franja. Lo decide la PANTALLA, no el ancho de la
 *  pista: en el teléfono parte en `FRANJA.zoomDelTelefono` (así se ve que se
 *  desliza y los anillos no se montan); en tableta y escritorio, siempre en ×1,
 *  aunque la tarjeta sea angosta (con tres tarjetas por fila la pista puede
 *  medir menos que un teléfono). */
function zoomDePartida(esTelefono) {
  return esTelefono ? FRANJA.zoomDelTelefono : 1;
}
/** `comp`: `{vs, cartera}` — la marca comparada se pinta rellena de su color
 *  (al 50 %) y las de la cartera con un anillo más grueso. `clave`: la
 *  dimensión, para el movimiento (cada marca entra desde el cero de la escala). */
function franjaDeFicha(ranking, bid, signo, comp, clave) {
  if (!ranking || ranking.length < 2) return null;
  const vs = comp && comp.vs ? comp.vs.id : null;
  const enCartera = new Set((comp && comp.cartera) || []);
  /* `W`: ancho del dibujo en px; crece con el zoom y la pista lo recorre. En el
   * teléfono `R`, `H` e `Y` son más grandes y crecen con las pilas (`apilar`). */
  let W = 300, H = 66, Y = 44, R = 4;
  const P = 10, MIN = signo ? -100 : 0, MAX = 100;
  const conPuntaje = (f) => typeof f.puntaje === "number" && isFinite(f.puntaje);
  const puntajes = ranking.filter(conPuntaje).map((f) => f.puntaje);
  /* `d0`–`d1`: el tramo de la escala que cubre el dibujo entero. */
  const [d0, d1] = (() => {
    if (!puntajes.length) return [MIN, MAX];
    const lo = Math.min(...puntajes), hi = Math.max(...puntajes);
    const m = (hi - lo) * FRANJA.respiro.fraccion + FRANJA.respiro.puntos;
    let a = Math.max(MIN, lo - m), b = Math.min(MAX, hi + m);
    if (b - a < FRANJA.tramoMinimo) {
      const c = (a + b) / 2;
      a = Math.max(MIN, c - FRANJA.tramoMinimo / 2); b = Math.min(MAX, a + FRANJA.tramoMinimo); a = b - FRANJA.tramoMinimo;
    }
    return [a, b];
  })();
  const xEn = (v, ancho) => P + ((v - d0) / (d1 - d0)) * (ancho - 2 * P);
  const sx = (v) => xEn(v, W);
  const yo = ranking.find((f) => f.id === bid);
  /* Las pilas del teléfono: fila de cada marca (0 = la del eje). */
  let PASO_PILA = 2 * R + 4;
  let FILA_DE = new Map();
  const filaDe = (f) => FILA_DE.get(f.id) || 0;
  const yDe = (f) => Y - filaDe(f) * PASO_PILA;
  const prioridad = (f) => (f.id === bid ? 0 : f.id === vs ? 1 : 2);
  function pilas(ancho) {
    const fila = new Map(), filas = [], sep = 2 * R + 2;
    ranking.filter(conPuntaje)
      .sort((a, b) => prioridad(a) - prioridad(b) || a.puntaje - b.puntaje)
      .forEach((f) => {
        const x = xEn(f.puntaje, ancho);
        let k = 0;
        while (k < FRANJA.pila - 1 && (filas[k] || []).some((x2) => Math.abs(x2 - x) < sep)) k++;
        (filas[k] = filas[k] || []).push(x);
        fila.set(f.id, k);
      });
    return { fila, n: Math.max(1, filas.length) };
  }
  const moviles = [];
  const mover = (n, k, v, pintar) => { moviles.push(n); return enMovimiento(n, k, v, pintar, 0); };
  const enSuSitio = (c, f) => mover(c, `franja|${clave}|${f.id}`, f.puntaje, (n, v) => n.setAttribute("cx", sx(v)));
  const svg = nodoSvg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img",
    "aria-label": `Posición entre las ${ranking.length} marcas del rubro` });
  const idClip = `franja-clip-${++FRANJAS_CREADAS}`;
  const defs = svgEl("defs");
  const clip = svgEl("clipPath", { id: idClip });
  const clipRect = svgEl("rect", { x: P - R - 3, y: 0, width: W - 2 * P + 2 * R + 6, height: H });
  clip.append(clipRect);
  defs.append(clip);
  svg.append(defs);
  const lineaEje = svgEl("line", { x1: P, x2: W - P, y1: Y + 9, y2: Y + 9 }, "eje");
  svg.append(lineaEje);
  const capaEje = svgEl("g");
  const capaRayas = svgEl("g", { "clip-path": `url(#${idClip})` }, "franja-rayas");
  const capaPuntos = svgEl("g", { "clip-path": `url(#${idClip})` });
  const capaRot = svgEl("g");
  const capaHits = svgEl("g", { "clip-path": `url(#${idClip})` });
  const capaSel = svgEl("g", { "clip-path": `url(#${idClip})` });
  svg.append(capaEje, capaRayas, capaPuntos, capaSel, capaRot, capaHits);
  /* Los anillos que muestra el globo llevan un aro de acento y el resto se
   * atenúa: en el teléfono no hay hover que lo aclare. */
  let SEL = [];
  function pintarSel() {
    capaSel.replaceChildren();
    svg.classList.toggle("con-sel", SEL.length > 0);
    SEL.forEach((g) => capaSel.append(svgEl("circle", { cx: dos(sx(g.puntaje)), cy: dos(yDe(g)), r: R + 3.5 }, "franja-sel")));
  }

  const puntos = [];
  const otras = ranking.filter((f) => f.id !== bid && f.id !== vs);
  otras.forEach((f) => {
    const c = svgEl("circle", { cx: sx(f.puntaje), cy: Y, r: R }, enCartera.has(f.id) ? "anillo-marca en-cartera" : "anillo-marca");
    puntos.push({ f, n: c });
    capaPuntos.append(enSuSitio(c, f));
  });
  const suya = vs ? ranking.find((f) => f.id === vs) : null;
  if (suya) {
    const c = svgEl("circle", { cx: sx(suya.puntaje), cy: Y, r: R + 1 }, "comparada");
    c.style.fill = colorDe(suya.puntaje, signo); c.style.fillOpacity = String(OPACIDAD_COMPARADA);
    c.setAttribute("pointer-events", "none");
    puntos.push({ f: suya, n: c });
    capaPuntos.append(enSuSitio(c, suya));
  }
  if (yo) {
    const p = svgEl("circle", { cx: sx(yo.puntaje), cy: Y, r: R + 1.5 }, "yo");
    p.style.fill = colorDe(yo.puntaje, signo);
    p.setAttribute("pointer-events", "none");
    puntos.push({ f: yo, n: p });
    capaPuntos.append(enSuSitio(p, yo));
  }

  /* La escala: marcas redondas, más cuanto más ancho el dibujo. */
  const textoDeMarca = (t, paso) => {
    const s = Math.abs(t).toFixed(paso < 1 ? 1 : 0).replace(".", ",");
    return t < 0 ? `${MENOS}${s}` : s;
  };
  function dibujarEje() {
    capaEje.replaceChildren();
    const marcas = marcasRedondas(d0, d1, Math.max(5, Math.min(60, Math.round(W / FRANJA.pxPorMarcaDelEje))));
    const paso = marcas.length > 1 ? marcas[1] - marcas[0] : 1;
    marcas.forEach((t) => {
      capaEje.append(svgEl("line", { x1: dos(sx(t)), x2: dos(sx(t)), y1: Y + 9, y2: Y + 12 }, "eje"));
      capaEje.append(svgEl("text", { x: dos(sx(t)), y: H - 1, "text-anchor": "middle" }, null, textoDeMarca(t, paso)));
    });
  }

  /* Rótulos de la marca de la ficha y de la comparada, con su rayita. Si se
   * pisarían (choque estimado con el ancho del texto), uno sube una línea y
   * el de abajo se ancla hacia el lado contrario al círculo del de arriba:
   * así la rayita del de arriba baja a su círculo sin cruzar el otro texto.
   * Un rótulo sube además por encima de las pilas que quedan bajo su texto. */
  let ANCHO_LETRA = 5.7, FILA = 11, SEP_ROT = 10;
  const BORDE_DEL_ROTULO = 45;
  const anclaDe = (x) => (x < BORDE_DEL_ROTULO ? "start" : x > W - BORDE_DEL_ROTULO ? "end" : "middle");
  /* El ancho del texto: medido cuando el SVG ya está en pantalla (la letra
   * puede ser otra que la estimada); antes, estimado por la cantidad de letras. */
  const ANCHOS_MEDIDOS = new Map();
  /* El alto de una línea de rótulo: el de la letra en pantalla, si es mayor. */
  let altoMedido = 0;
  const filaDeRotulo = () => Math.max(FILA, altoMedido);
  const anchoDe = (f) => ANCHOS_MEDIDOS.get(f.id) || f.nombre.length * ANCHO_LETRA;
  const cajaDe = (f) => {
    const x = sx(f.puntaje), w = anchoDe(f), an = anclaDe(x);
    return an === "start" ? [x, x + w] : an === "end" ? [x - w, x] : [x - w / 2, x + w / 2];
  };
  const rotulos = [];
  const rotular = (f, clase, color) => {
    const raya = svgEl("line", { y2: Y - R - 2.5 }, "franja-raya");
    raya.style.stroke = color;
    const t = svgEl("text", null, `franja-rot ${clase}`, f.nombre);
    t.style.fill = color;
    const r = { f, t, raya, ancla: null, fila: 0 };
    mover(t, `franja|${clave}|${f.id}|rotulo`, f.puntaje, (n, v) => {
      const x = sx(v);
      const fuera = x < P - 1 || x > W - P + 1;
      n.style.display = fuera ? "none" : "";
      raya.style.display = fuera ? "none" : "";
      n.setAttribute("x", dos(x));
      n.setAttribute("text-anchor", r.ancla || anclaDe(x));
      raya.setAttribute("x1", dos(x)); raya.setAttribute("x2", dos(x));
    });
    capaRayas.append(raya);
    capaRot.append(t);
    rotulos.push(r);
  };
  if (yo) rotular(yo, "rot-yo", colorDelArco(yo.puntaje, signo));
  if (suya) rotular(suya, "rot-comparada", colorDelArco(suya.puntaje, signo));
  /* El de abajo, anclado lejos del círculo del de arriba, si cabe en la franja. */
  const anclaLejos = (abajo, arriba) => {
    const x = sx(abajo.f.puntaje), w = anchoDe(abajo.f);
    if (sx(arriba.f.puntaje) > x) return x - w >= 0 ? "end" : null;
    return x + w <= W ? "start" : null;
  };
  function acomodarRotulos() {
    rotulos.forEach((r) => { r.ancla = null; r.fila = 0; });
    if (rotulos.length === 2) {
      const [a0, a1] = cajaDe(yo), [b0, b1] = cajaDe(suya);
      if (b0 < a1 + 6 && a0 < b1 + 6) {
        /* Sube la comparada; si la marca no puede apartarse, sube la marca. */
        const [ry, rs] = rotulos;
        const pares = [[ry, rs], [rs, ry]];
        const par = pares.find(([abajo, arriba]) => anclaLejos(abajo, arriba)) || pares[0];
        par[0].ancla = anclaLejos(par[0], par[1]);
        par[1].fila = 1;
      }
    }
    rotulos.forEach((r) => {
      const [c0, c1] = cajaDe(r.f);
      const pila = ranking.reduce((m, g) => { const x = sx(g.puntaje); return x > c0 - R && x < c1 + R ? Math.max(m, filaDe(g)) : m; }, 0);
      const yTexto = Y - SEP_ROT - r.fila * filaDeRotulo() - pila * PASO_PILA;
      r.t.setAttribute("y", yTexto);
      r.t.setAttribute("text-anchor", r.ancla || anclaDe(sx(r.f.puntaje)));
      r.raya.setAttribute("y1", yTexto + 3);
      r.raya.setAttribute("y2", yDe(r.f) - R - 2.5);
    });
  }

  /* El globo propio: las marcas bajo el puntero, con puntaje y puesto. Un clic
   * o un toque en un anillo lo deja fijo hasta tocar otra cosa. */
  const caja = nodo("div", "franja-caja");
  const globo = nodo("div", "franja-globo");
  globo.hidden = true;
  const hits = [];
  let FIJO = false;
  /* El último globo abierto: al hacer zoom se vuelve a colocar sobre su anillo. */
  let GLOBO_ULT = null;
  let arrastre = null;
  const ocultar = () => { globo.hidden = true; SEL = []; pintarSel(); };
  ranking.forEach((f) => {
    const hit = svgEl("circle", { cx: sx(f.puntaje), cy: Y, r: R + 4 }, "hit");
    /* `solo`: lo abre el paso a paso de ‹ ›; se marca solo esa marca (aunque
     * comparta puntaje) y su fila en el globo. */
    const mostrar = (solo) => {
      if (arrastre && arrastre.movio) return;
      GLOBO_ULT = { mostrar, solo };
      const cerca = ranking.filter((g) => Math.abs(sx(g.puntaje) - sx(f.puntaje)) < 2 * R && filaDe(g) === filaDe(f))
        .sort((a, b) => (b.puntaje || 0) - (a.puntaje || 0));
      globo.replaceChildren(...cerca.map((g) => {
        const sw = nodo("i");
        if (g.id === bid) sw.style.background = colorDe(g.puntaje, signo);
        else if (g.id === vs) { sw.style.background = colorDe(g.puntaje, signo); sw.style.opacity = String(OPACIDAD_COMPARADA); }
        else sw.className = "anillo";
        return nodo("div", solo && g === f ? "fg-fila fg-actual" : "fg-fila", sw, nodo("span", g.id === bid ? "fg-nom yo" : "fg-nom", g.nombre),
          nodo("b", null, signo ? conSigno(g.puntaje) : fmt(g.puntaje)), nodo("span", "fg-u", "pts"),
          g.puesto ? nodo("span", "fg-p", `${g.puesto}º`) : nodo("span"));
      }));
      if (cerca.length > 2) globo.append(nodo("div", "fg-nota", SIN_MOUSE() ? "Acerca con + para separarlos" : "Acerca con + o ⌘/Ctrl + scroll"));
      globo.hidden = false;
      SEL = solo ? [f] : cerca; pintarSel();
      if (typeof caja.getBoundingClientRect !== "function") return;
      const cj = caja.getBoundingClientRect(), h = hit.getBoundingClientRect();
      const x = h.left + h.width / 2 - cj.left;
      globo.style.left = `${Math.max(0, Math.min(cj.width - globo.offsetWidth, x - globo.offsetWidth / 2))}px`;
      globo.style.top = `${h.top - cj.top - globo.offsetHeight - 8}px`;
    };
    hit._mostrar = mostrar;
    hit.addEventListener("pointerenter", () => mostrar());
    hit.addEventListener("click", () => { FIJO = true; elegir(f); mostrar(); });
    hit.addEventListener("pointerleave", (e) => { if (!FIJO && !ES_TOQUE(e)) ocultar(); });
    hit.addEventListener("pointerup", (e) => { if (ES_TOQUE(e)) { FIJO = true; elegir(f); mostrar(); } });
    capaHits.append(hit);
    hits.push({ f, hit });
  });
  alTocarFuera(caja, (t) => (t.classList && t.classList.contains("hit")) || !!(t.closest && t.closest(".cg-zoom")), () => { FIJO = false; ocultar(); });

  /* ── La pista: scroll nativo (inercia, sin pelear con el carril de la ficha
   * en el teléfono) y zoom por botones ── */
  const suave = () => !(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const pista = nodo("div", "franja-pista");
  pista.tabIndex = 0;
  pista.setAttribute("role", "group");
  pista.setAttribute("aria-label", "Marcas del rubro; desliza de lado para recorrerlas");
  pista.append(svg);
  /* El riel es un minimapa: una marca por anillo y el asa como ventana; se toca
   * o se arrastra para ir a esa zona. */
  const asa = nodo("i");
  const mapa = nodo("span", "franja-mapa");
  const riel = nodo("div", "franja-riel", mapa, asa);
  riel.setAttribute("aria-hidden", "true");
  /* `VW`: ancho de la pista; `Z`: zoom; `ZINI`: el de partida. */
  let Z = 1, ZINI = 1, VW = 300;
  /* Alto reservado que no usan las pilas, y el bloque `.franja` que lo lleva arriba. */
  let HOLGURA = 0, RAIZ = null;
  /* El scroll de la pista al abrir el último globo: un scroll propio (zoom,
   * salto) no lo cierra. */
  let ultimo = 0;
  const enTelefono = () => !!(window.matchMedia && window.matchMedia("(max-width: 620px)").matches);
  function apilar() {
    const movil = enTelefono();
    /* En el teléfono todo más grande y aireado: anillos, rótulos y números del
     * eje (el CSS sube las letras a juego). */
    R = movil ? 5.5 : 4; PASO_PILA = 2 * R + 4;
    ANCHO_LETRA = movil ? 7.4 : 5.7; FILA = movil ? 15 : 11; SEP_ROT = movil ? 14 : 10;
    const h0 = movil ? 82 : 66, y0 = movil ? 48 : 44;
    if (!movil) { FILA_DE = new Map(); H = h0; Y = y0; HOLGURA = 0; return; }
    const ahora = pilas(W);
    FILA_DE = ahora.fila;
    /* El alto se reserva para el zoom más alejado (el más apilado): así los
     * botones no saltan al acercar. El dibujo mide solo las pilas que usa; lo
     * que sobra va como `--franja-holgura` arriba del bloque. */
    const alto = (pilas(Math.max(FRANJA.anchoMinimo, VW)).n - 1) * PASO_PILA;
    const usado = Math.min(alto, (ahora.n - 1) * PASO_PILA);
    Y = y0 + usado; H = h0 + usado; HOLGURA = alto - usado;
  }
  function pintarMapa() {
    mapa.replaceChildren(...ranking.filter(conPuntaje).map((f) => {
      const m = nodo("b", f.id === bid ? "yo" : f.id === vs ? "comparada" : null);
      m.style.left = `${dos((xEn(f.puntaje, VW) / VW) * 100)}%`;
      if (f.id === bid || f.id === vs) m.style.background = colorDe(f.puntaje, signo);
      return m;
    }));
  }
  /* Si la persona usa el zoom o mueve una franja, el tutorial se retira. */
  const avisarUso = () => {
    if (typeof CustomEvent === "function" && typeof document.dispatchEvent === "function")
      document.dispatchEvent(new CustomEvent("cg-franja-uso", { detail: caja }));
  };
  let enRiel = false;
  const irAlRiel = (e) => {
    const r = riel.getBoundingClientRect();
    pista.scrollLeft = acotar((e.clientX - r.left) / r.width, 0, 1) * pista.scrollWidth - pista.clientWidth / 2;
  };
  riel.addEventListener("pointerdown", (e) => {
    /* En ×1 no hay adónde ir; el riel sigue recibiendo el toque (con
     * `touch-action: none`) para que el gesto no mueva la fila. */
    if (e.button > 0 || riel.classList.contains("sin-recorrido")) return;
    e.preventDefault();
    enRiel = true;
    riel.setPointerCapture(e.pointerId);
    riel.classList.add("arrastrando");
    avisarUso();
    irAlRiel(e);
  });
  riel.addEventListener("pointermove", (e) => { if (enRiel) irAlRiel(e); });
  const soltarRiel = () => { enRiel = false; riel.classList.remove("arrastrando"); };
  riel.addEventListener("pointerup", soltarRiel);
  riel.addEventListener("pointercancel", soltarRiel);
  const pxYo = () => (yo && conPuntaje(yo) ? sx(yo.puntaje) : W / 2);
  const centrarEn = (px, anim) => {
    const left = px - (pista.clientWidth || 0) / 2;
    if (typeof pista.scrollTo === "function") pista.scrollTo({ left, behavior: anim && suave() ? "smooth" : "auto" });
    else pista.scrollLeft = left;
  };
  function aplicar() {
    W = Math.max(FRANJA.anchoMinimo, VW * Z);
    apilar();
    if (RAIZ && typeof RAIZ.style.setProperty === "function") RAIZ.style.setProperty("--franja-holgura", `${dos(HOLGURA)}px`);
    svg.setAttribute("viewBox", `0 0 ${dos(W)} ${H}`);
    svg.style.width = `${dos(W)}px`;
    svg.style.height = `${H}px`;
    clipRect.setAttribute("x", P - R - 3);
    clipRect.setAttribute("width", W - 2 * P + 2 * R + 6);
    clipRect.setAttribute("height", H);
    lineaEje.setAttribute("x2", W - P);
    lineaEje.setAttribute("y1", Y + 9); lineaEje.setAttribute("y2", Y + 9);
    moviles.forEach((n) => { const m = n._mov; if (m) m.pintar(n, m.actual !== undefined ? m.actual : m.valor); });
    puntos.forEach(({ f, n }) => {
      n.setAttribute("cy", dos(yDe(f)));
      n.setAttribute("r", R + (f === yo ? 1.5 : f === suya ? 1 : 0));
    });
    hits.forEach(({ f, hit }) => {
      hit.setAttribute("cx", dos(sx(f.puntaje))); hit.setAttribute("cy", dos(yDe(f))); hit.setAttribute("r", R + 4);
    });
    pintarMapa();
    if (SEL.length) pintarSel();
    dibujarEje();
    acomodarRotulos();
  }
  /* Acerca o aleja dejando bajo el mismo punto de la pantalla lo que estaba en
   * `centro` (px del dibujo). */
  function zoomA(nz, centro) {
    nz = acotar(nz, 1, FRANJA.zoomMaximo);
    if (Math.abs(nz - Z) < 1e-6) return;
    const c = centro !== undefined ? centro : pista.scrollLeft + pista.clientWidth / 2;
    const pantalla = c - pista.scrollLeft, fr = c / W;
    Z = nz;
    aplicar();
    pista.scrollLeft = fr * W - pantalla;
    ultimo = pista.scrollLeft;
    estado();
    /* Con un globo abierto, se recoloca sobre su anillo con el nuevo zoom. */
    if (!globo.hidden && GLOBO_ULT) GLOBO_ULT.mostrar(GLOBO_ULT.solo);
  }
  /* El zoom de los botones parte de la marca del globo, si está a la vista; si
   * no, de la marca de la ficha, si está a la vista. */
  const aLaVista = (x) => x >= pista.scrollLeft && x <= pista.scrollLeft + pista.clientWidth;
  const centroBoton = () => {
    if (SEL.length && conPuntaje(SEL[0]) && aLaVista(sx(SEL[0].puntaje))) return sx(SEL[0].puntaje);
    return aLaVista(pxYo()) ? pxYo() : undefined;
  };
  const reponer = () => { Z = ZINI; aplicar(); centrarEn(pxYo(), false); estado(); };
  const btn = (nombre, d, clase, alHacer) => botonDeZoom(nombre, d, clase, () => { avisarUso(); alHacer(); });
  const menos = btn("Alejar", TRAZO.menos, "cg-menos", () => zoomA(Z / FRANJA.pasoDelBoton, centroBoton()));
  const mas = btn("Acercar", TRAZO.mas, "cg-mas-zoom", () => zoomA(Z * FRANJA.pasoDelBoton, centroBoton()));
  const nivel = nodo("span", "cg-zoom-nivel");
  nivel.setAttribute("aria-live", "polite");
  /* ‹ · ›: las flechas saltan a la marca anterior o siguiente por puntaje (una
   * por una, también si empatan) y abren su globo; el punto del medio, del
   * color de la marca de la ficha, vuelve a ella. */
  const ORDEN = ranking.filter(conPuntaje)
    .sort((a, b) => a.puntaje - b.puntaje || (b.puesto || 0) - (a.puesto || 0) || String(a.nombre).localeCompare(String(b.nombre), "es"));
  let ACTUAL = Math.max(0, ORDEN.findIndex((f) => f.id === bid));
  function elegir(f) { const k = ORDEN.indexOf(f); if (k >= 0) ACTUAL = k; estado(); }
  function irAMarca(k) {
    ACTUAL = acotar(k, 0, ORDEN.length - 1);
    const f = ORDEN[ACTUAL], h = hits.find((x) => x.f === f);
    if (!f || !h) return;
    centrarEn(sx(f.puntaje), false);
    ultimo = pista.scrollLeft;
    FIJO = true;
    h.hit._mostrar(true);
    estado();
  }
  const atras = btn("Marca anterior", TRAZO.atras, "cg-atras", () => irAMarca(ACTUAL - 1));
  const adelante = btn("Marca siguiente", TRAZO.adelante, "cg-adelante", () => irAMarca(ACTUAL + 1));
  const punto = btn(yo ? `Volver a ${yo.nombre}` : "Volver al centro", "", "cg-zoom-punto", () => {
    if (yo) irAMarca(ORDEN.indexOf(yo)); else centrarEn(W / 2, true);
  });
  const disco = svgEl("circle", { cx: LADO_ICONO / 2, cy: LADO_ICONO / 2, r: 4.5 });
  disco.style.fill = yo ? colorDe(yo.puntaje, signo) : "currentColor";
  disco.style.stroke = "none";
  punto.replaceChildren(nodoSvg("svg", { viewBox: [0, 0, LADO_ICONO, LADO_ICONO].join(" "), width: LADO_ICONO, height: LADO_ICONO,
    "aria-hidden": "true" }, null, disco));
  const pasos = nodo("div", "cg-zoom-grupo cg-pasos", atras, punto, adelante);
  const lupa = nodo("div", "cg-zoom-grupo cg-zoom-lupa", menos, nivel, mas);
  const zoom = nodo("div", "cg-zoom", pasos, lupa);

  function estado() {
    const ancho = pista.scrollWidth || 0, vis = pista.clientWidth || 0, x = pista.scrollLeft || 0, tope = Math.max(0, ancho - vis);
    pista.classList.toggle("hay-izq", x > 2);
    pista.classList.toggle("hay-der", x < tope - 2);
    /* Sin recorrido (×1) el riel queda a la vista pero inactivo, y la pista no
     * se recorre: deslizar de lado sobre los anillos movía la fila entera de
     * la tarjeta (el carril de la ficha en el teléfono). */
    riel.classList.toggle("sin-recorrido", tope < 2);
    pista.classList.toggle("sin-recorrido", tope < 2);
    atras.disabled = ACTUAL <= 0;
    adelante.disabled = ACTUAL >= ORDEN.length - 1;
    if (ancho) { asa.style.width = `${(vis / ancho) * 100}%`; asa.style.left = `${(x / ancho) * 100}%`; }
    menos.disabled = Z <= 1 + 1e-9;
    mas.disabled = Z >= FRANJA.zoomMaximo - 1e-9;
    nivel.textContent = textoDeZoom(Z);
  }
  pista.addEventListener("scroll", () => {
    estado();
    if (!globo.hidden && Math.abs(pista.scrollLeft - ultimo) > 1) { FIJO = false; ocultar(); }
    ultimo = pista.scrollLeft;
  }, { passive: true });

  /* La rueda con ⌘/Ctrl (y el pellizco del trackpad, que llega así) acerca
   * bajo el puntero; el scroll horizontal y el toque ya mueven la pista. */
  const SENSIBILIDAD_DE_LA_RUEDA = 0.01;
  pista.addEventListener("wheel", (e) => {
    if (!e.ctrlKey && !e.metaKey) return;
    e.preventDefault();
    avisarUso();
    zoomA(Z * Math.exp(-e.deltaY * SENSIBILIDAD_DE_LA_RUEDA), pista.scrollLeft + (e.clientX - pista.getBoundingClientRect().left));
  }, { passive: false });
  /* Con mouse, arrastrar la pista la desliza (el toque usa el scroll nativo). */
  pista.addEventListener("pointerdown", (e) => {
    if (e.pointerType !== "mouse" || e.button !== 0 || pista.scrollWidth <= pista.clientWidth + 1) return;
    arrastre = { x: e.clientX, l: pista.scrollLeft, movio: false };
  });
  pista.addEventListener("pointermove", (e) => {
    if (!arrastre) return;
    const dx = e.clientX - arrastre.x;
    if (!arrastre.movio) {
      if (Math.abs(dx) < 4) return;
      arrastre.movio = true;
      pista.setPointerCapture(e.pointerId);
      pista.classList.add("arrastrando");
      FIJO = false; ocultar(); avisarUso();
    }
    pista.scrollLeft = arrastre.l - dx;
  });
  const soltar = () => { arrastre = null; pista.classList.remove("arrastrando"); };
  pista.addEventListener("pointerup", soltar);
  pista.addEventListener("pointercancel", soltar);
  /* Doble clic repone el zoom solo con mouse: en el teléfono un doble toque al
   * deslizar lo devolvía al inicio sin querer. */
  pista.addEventListener("dblclick", () => { if (window.matchMedia && window.matchMedia("(hover: hover) and (pointer: fine)").matches) reponer(); });
  /* Un toque en la pista o en el riel cuenta como uso: el tutorial se retira. */
  pista.addEventListener("touchstart", avisarUso, { passive: true });
  riel.addEventListener("touchstart", avisarUso, { passive: true });

  /* Se mide la pista al montarla y cuando cambia de ancho (giro del teléfono). */
  let primera = true;
  function medirPista() {
    const vw = pista.clientWidth;
    /* Un ancho absurdo es el bucle de medida, no una pantalla. */
    if (!vw || vw > FRANJA.anchoAbsurdo || (!primera && vw === VW)) return;
    const ancla = pista.scrollLeft + vw / 2;
    VW = vw;
    if (primera) {
      primera = false;
      ZINI = zoomDePartida(enTelefono());
      Z = ZINI;
      aplicar();
      centrarEn(pxYo(), false);
      /* Otra vez tras el primer pintado: si la pista aún no tenía el ancho
       * nuevo, el scroll quedaba en 0 y la franja no partía en la marca. */
      requestAnimationFrame(() => { if (!pista.scrollLeft || Math.abs(pista.scrollLeft + pista.clientWidth / 2 - pxYo()) > 2) centrarEn(pxYo(), false); });
    } else {
      const fr = ancla / W;
      aplicar();
      pista.scrollLeft = fr * W - vw / 2;
    }
    estado();
  }
  if (typeof ResizeObserver === "function") new ResizeObserver(medirPista).observe(pista);

  /* Para el tutorial animado: las mismas acciones que el zoom y el
   * deslizamiento, sin eventos del mouse. */
  caja._demo = {
    zoom: (f) => zoomA(Z * f, centroBoton()),
    mover: (fr) => { pista.scrollLeft += fr * pista.clientWidth; },
    pos: () => pista.scrollLeft,
    centrar: () => centrarEn(pxYo(), false),
    fijar: (x) => { pista.scrollLeft = x; },
    reponer,
  };
  caja.append(pista, riel, globo, zoom);
  const medirRotulos = () => {
    rotulos.forEach((r) => {
      try {
        const w = r.t.getComputedTextLength(); if (w > 0) ANCHOS_MEDIDOS.set(r.f.id, w);
        const h = r.t.getBBox().height; if (h + 1 > altoMedido) altoMedido = h + 1;
      } catch { /* sin medida */ }
    });
    acomodarRotulos();
  };
  /* Si `letraMinima` agranda la letra de los rótulos, se miden de nuevo y se vuelven a acomodar. */
  caja._remedir = () => { if (svg.isConnected) medirRotulos(); };
  /* Ya en pantalla, se miden los rótulos de verdad y se vuelven a acomodar. */
  if (typeof requestAnimationFrame === "function") requestAnimationFrame(() => {
    if (!svg.isConnected) return;
    /* La primera medida va aquí y no solo en el observador: este cuadro corre
     * antes que él, y así lo primero que se ve ya es la franja a su ancho. */
    medirPista();
    medirRotulos();
  });
  RAIZ = nodo("div", "franja",
    nodo("div", "mini-tit", `Su rubro · ${contar(ranking.length, "marca", "marcas")}`),
    caja,
    nodo("p", "small muted", `Cada anillo es una marca del rubro, ubicada según su puntaje; el punto de color es ${yo ? yo.nombre : "esta marca"}.` +
      (suya ? ` El punto del mismo color, más claro, es ${suya.nombre}.` : "") + (enCartera.size ? " Los anillos gruesos son las demás marcas de tu selección." : "")));
  aplicar();
  estado();
  return RAIZ;
}

/* ── El reloj: arco de 270° abierto abajo, con la escala en su borde ──
 *
 * Las puntas son redondas y terminan EN el valor: cada arco se acorta en el
 * radio de su punta (`tramoExacto`); un valor que no alcanza para dos puntas
 * es un punto. Las marcas de la escala van en el borde exterior del arco del
 * dato. El promedio es una raya que cruza el arco, rotulada a su lado en tres
 * líneas (Promedio / categoría / cifra en pts); bajo el reloj, la diferencia
 * con el promedio (o con la comparada, al comparar). */
/* Constantes de dibujo: números que definen la geometría, no miden nada. */
const MEDIA_VUELTA = 180;
const MITAD = 50;
const LADO_MUESTRA = 14;
const SEPARACION_GLOBO = 14;
/* `dif`: a qué fracción del radio, bajo el centro, va la diferencia con el promedio. */
const MED = { w: 260, h: 214, cx: 130, cy: 116, r: 70, grosor: 16, ini: 135, arco: 270, grosorc: 7, dif: 0.97 };
/** El rótulo del promedio: alto de cada una de sus tres líneas. */
const ROT_PROM = { linea: 12, separacion: 15, extraVertical: 9 };
/** El nombre de la categoría de la ficha en pantalla, para el rótulo del
 *  promedio. Lo fija `pintarFichaComparada`. */
let CATEGORIA_DE_LA_FICHA = null;
const dos = (n) => n.toFixed(2);
const enArco = (r, a) => [MED.cx + r * Math.cos((a * Math.PI) / 180), MED.cy + r * Math.sin((a * Math.PI) / 180)];
function trazo(r, a0, a1) {
  if (a1 < a0) [a0, a1] = [a1, a0];
  if (a1 - a0 < 0.05) a1 = a0 + 0.05;
  const [x0, y0] = enArco(r, a0), [x1, y1] = enArco(r, a1);
  const grande = a1 - a0 > MEDIA_VUELTA ? 1 : 0;
  return `M${dos(x0)} ${dos(y0)}A${r} ${r} 0 ${grande} 1 ${dos(x1)} ${dos(y1)}`;
}
const fraccion = (v, signo) => (signo ? (acotar(v, -100, 100) + 100) / 200 : acotar(v, 0, 100) / 100);
const angulo = (f) => MED.ini + MED.arco * f;
const escalaDe = (signo) => (signo ? `de ${MENOS}100 a +100` : "de 0 a 100");
/** Cuántos grados ocupa la punta redondeada de un trazo de grosor `g` en el radio `r`. */
const gradosDePunta = (r, g) => ((g / 2) / r) * (MEDIA_VUELTA / Math.PI);
/** Un tramo de arco de `a0` a `a1` con puntas redondeadas que terminan
 *  exactamente en `a0` y `a1`. Devuelve `{d}` (el trazo, ya acortado) o
 *  `{punto: [x, y], radio}` cuando el tramo es más corto que dos puntas. */
function tramoExacto(r, g, a0, a1) {
  if (a1 < a0) [a0, a1] = [a1, a0];
  const p = gradosDePunta(r, g);
  if (a1 - a0 >= 2 * p) return { d: trazo(r, a0 + p, a1 - p), ini: a0 + p, fin: a1 - p };
  const largo = ((a1 - a0) * Math.PI / MEDIA_VUELTA) * r;
  return { punto: enArco(r, (a0 + a1) / 2), radio: Math.max(1.5, Math.min(g / 2, largo / 2)) };
}
/** Pinta un tramo exacto en `path` o, si es un punto, en `punto` (un <circle>).
 *  El que no se usa queda oculto y sin geometría: así el final de un
 *  movimiento es idéntico al dibujo sin movimiento. */
function ponerTramo(path, punto, t) {
  if (t.d) {
    path.setAttribute("d", t.d); path.style.display = "";
    punto.style.display = "none"; ["cx", "cy", "r"].forEach((a) => punto.removeAttribute(a));
    return;
  }
  path.style.display = "none"; path.removeAttribute("d");
  punto.style.display = "";
  punto.setAttribute("cx", dos(t.punto[0])); punto.setAttribute("cy", dos(t.punto[1])); punto.setAttribute("r", dos(t.radio));
}

/** El color de los arcos del reloj (y de las series de cada marca): no
 *  depende de la cifra, solo del signo. Azul en Visibilidad; verde, rojo o
 *  gris según el signo en las escalas con signo. La marca comparada usa el
 *  mismo, al 50 % de opacidad. */
const colorDelArco = (v, signo) => (!signo ? "var(--vis-100)" : v < 0 ? "var(--div-neg)" : v > 0 ? "var(--div-pos)" : "var(--div-0)");
/** La opacidad de la marca comparada (y de las demás de la cartera). */
const OPACIDAD_COMPARADA = 0.5;
/** El mismo color al 50 %, para donde no se puede usar `opacity`. */
const colorAlMedio = (color) => `color-mix(in srgb, ${color} ${MITAD}%, transparent)`;

/** La marca del promedio en la leyenda: la misma raya que cruza el arco. */
function muestraDelPromedio() {
  const s = nodoSvg("svg", { viewBox: `0 0 ${LADO_MUESTRA} ${LADO_MUESTRA}`, class: "muestra-prom", "aria-hidden": "true" });
  const L = LADO_MUESTRA;
  s.append(svgEl("line", { x1: L / 2, y1: 1, x2: L / 2, y2: L - 1 }, "prom-halo"));
  s.append(svgEl("line", { x1: L / 2, y1: 1, x2: L / 2, y2: L - 1 }, "cuna prom-raya"));
  const m = PIN_PROMEDIO.medio, alto = PIN_PROMEDIO.punta - 1;
  s.append(svgEl("polygon", { points: [[L / 2 - m, 0], [L / 2 + m, 0], [L / 2, alto]].map((p) => p.join(",")).join(" ") }, "prom-pin"));
  return s;
}
/** El pin del promedio: punta de `punta` px hacia el arco, base de 2×`medio`. */
const PIN_PROMEDIO = { punta: 7, medio: 4.5 };

/** El brillo del arco: una luz (campana suave, en un tono claro del mismo
 *  color) que viaja por el propio arco, de inicio a fin, y descansa antes de
 *  repetir. Se arma con tramos finos del arco cuya opacidad sube y baja en
 *  secuencia, así la luz sigue la curva y no un plano. Con `pathLength` = 100
 *  todo se mide en % del arco. Un arco corto no lleva brillo: no hay
 *  recorrido que mostrar y se vería como una mancha. */
/* `mezcla`: porcentaje del color del arco en el tono claro. `largoMinimo`: px
 * de arco por debajo de los cuales no hay brillo. El viaje dura `largo /
 * pxPorSegundo` segundos, acotado a [viajeMin, viajeMax], y luego `pausa` s.
 * `tramos`: cuántos tramos finos. `mitad`: medio ancho de la luz, en fracción
 * del arco. `pico`: opacidad máxima. */
const BRILLO = {
  mezcla: 40,
  largoMinimo: 90,
  pxPorSegundo: 170,
  viajeMin: 0.9,
  viajeMax: 2.4,
  pausa: 3,
  tramos: 90,
  mitad: 0.3,
  pico: 0.26,
  solape: 0.1,
};
const PORCIENTO = 100;
/** El brillo de un arco de `largoPx`: `{nodo, poner(t)}` (`t`, el tramo de
 *  `tramoExacto`), o `null` si el arco es corto. */
function brilloDelArco(color, grosor, largoPx) {
  if (!(largoPx >= BRILLO.largoMinimo)) return null;
  const tono = `color-mix(in srgb, ${color} ${BRILLO.mezcla}%, #ffffff)`;
  const viaje = acotar(largoPx / BRILLO.pxPorSegundo, BRILLO.viajeMin, BRILLO.viajeMax), ciclo = viaje + BRILLO.pausa;
  const N = BRILLO.tramos, paso = PORCIENTO / N, mitad = BRILLO.mitad, fViaje = viaje / ciclo;
  /* Instante (fracción del ciclo) en que el centro de la luz pasa por la posición x (0..1). */
  const cuando = (x) => ((x + mitad) / (1 + 2 * mitad)) * fViaje;
  const g = svgEl("g", { "aria-hidden": "true" }, "progreso-brillo");
  const tramos = [], puntas = [];
  for (let k = 0; k < N; k++) {
    const c = (k + 0.5) / N;
    const tiempos = [0], valores = [0];
    for (let u = -1; u <= 1.0001; u += 0.25) {
      tiempos.push(Math.max(tiempos[tiempos.length - 1] + 1e-6, cuando(c + u * mitad)));
      valores.push(+(BRILLO.pico * (0.5 + 0.5 * Math.cos(Math.PI * u))).toFixed(3));
    }
    tiempos.push(1); valores.push(0);
    /* Cada tramo se alarga un poco (`solape`) para que no queden rendijas entre tramos. */
    const tr = svgEl("path", { fill: "none", "stroke-width": dos(grosor), "stroke-linecap": "butt",
      pathLength: PORCIENTO, "stroke-dasharray": [dos(paso + BRILLO.solape), 4 * PORCIENTO].join(" "), "stroke-dashoffset": dos(-k * paso), "stroke-opacity": 0 }, "brillo-tramo");
    tr.style.stroke = tono;
    const an = svgEl("animate", { attributeName: "stroke-opacity", values: valores.join(";"),
      keyTimes: tiempos.map((x) => x.toFixed(5)).join(";"), dur: `${ciclo.toFixed(2)}s`, repeatCount: "indefinite" });
    tr.append(an);
    tramos.push(tr);
    g.append(tr);
    /* Las puntas redondas del arco se cubren con un semicírculo que late igual
     * que el primer y el último tramo (con puntas redondas en los propios
     * tramos se doblaba la luz cerca del inicio). */
    if (k === 0 || k === N - 1) {
      const cap = svgEl("path", { stroke: "none", "fill-opacity": 0 }, "brillo-punta");
      cap.style.fill = tono;
      cap.append(svgEl("animate", { attributeName: "fill-opacity", values: valores.join(";"),
        keyTimes: tiempos.map((x) => x.toFixed(5)).join(";"), dur: `${ciclo.toFixed(2)}s`, repeatCount: "indefinite" }));
      cap.dataset.lado = k === 0 ? "ini" : "fin";
      puntas.push(cap);
      g.append(cap);
    }
  }
  const poner = (t, r) => {
    if (!t.d) { g.style.display = "none"; return; }
    tramos.forEach((tr) => tr.setAttribute("d", t.d));
    const h = grosor / 2;
    puntas.forEach((cap) => {
      const ini = cap.dataset.lado === "ini", ang = ini ? t.ini : t.fin;
      const [x, y] = enArco(r, ang);
      const nx = Math.cos(ang * Math.PI / MEDIA_VUELTA) * h, ny = Math.sin(ang * Math.PI / MEDIA_VUELTA) * h;
      cap.setAttribute("d", `M${dos(x + nx)} ${dos(y + ny)}A${dos(h)} ${dos(h)} 0 0 ${ini ? 0 : 1} ${dos(x - nx)} ${dos(y - ny)}Z`);
    });
    g.style.display = "";
  };
  return { nodo: g, poner };
}

/** Radio del arco de la comparada: pegado POR FUERA del de la marca. */
const RADIO_COMPARADA = MED.r + MED.grosor / 2 + 2 + MED.grosorc / 2;
/** Las series del reloj, en un único punto de pintura: la marca de la ficha
 *  (arco grueso, del color de su valor) y, si hay, la marca comparada (arco
 *  delgado por fuera, de su color propio). Cada arco es un trazo o, si el
 *  valor no alcanza para sus dos puntas, un punto; se mueve desde el cero de
 *  la escala (`clave`: la dimensión). */
function pintarSeriesDelReloj(svg, series, signo, clave) {
  series.forEach((s) => {
    if (s.valor === null || s.valor === undefined) return;
    const r = s.comparada ? RADIO_COMPARADA : MED.r, grosor = s.comparada ? MED.grosorc : MED.grosor;
    const contorno = svgEl("path", { "stroke-width": grosor + 2.5, "stroke-linecap": "round" }, "contorno");
    const contornoPunto = svgEl("circle", null, "contorno-punto");
    const p = svgEl("path", { fill: "none", "stroke-width": grosor, "stroke-linecap": "round" },
      s.comparada ? "progreso comparada" : "progreso");
    const punto = svgEl("circle", null, s.comparada ? "progreso-punto comparada" : "progreso-punto");
    const color = colorDelArco(s.valor, signo);
    p.style.stroke = color; punto.style.fill = color;
    if (s.comparada) { p.style.strokeOpacity = String(OPACIDAD_COMPARADA); punto.style.fillOpacity = String(OPACIDAD_COMPARADA); }
    svg.append(contorno, contornoPunto);
    /* El brillo: una luz que recorre el arco de la marca. Con movimiento
     * reducido el CSS lo apaga. */
    const largoPx = Math.abs(angulo(fraccion(s.valor, signo)) - angulo(signo ? 0.5 : 0)) * Math.PI / MEDIA_VUELTA * r;
    const brillo = s.comparada ? null : brilloDelArco(color, grosor, largoPx);
    enMovimiento(p, `reloj|${clave}|${s.comparada ? "comparada" : "propia"}`, s.valor, (n, v) => {
      const t = tramoExacto(r, grosor, angulo(signo ? 0.5 : 0), angulo(fraccion(v, signo)));
      ponerTramo(n, punto, t);
      ponerTramo(contorno, contornoPunto, t.d ? t : { ...t, radio: t.radio + 1.25 });
      if (brillo) brillo.poner(t, r);
    }, 0);
    svg.append(s.ayuda ? conAyuda(p, s.ayuda) : p, s.ayuda ? conAyuda(punto, s.ayuda) : punto);
    if (brillo) svg.append(brillo.nodo);
  });
}

/** Parte un nombre largo en dos líneas por el espacio más cercano al medio. */
function nombreEnLineas(nombre) {
  if (nombre.length <= 12 || !nombre.includes(" ")) return [nombre];
  const medio = nombre.length / 2;
  let corte = -1;
  for (let k = 0; k < nombre.length; k++) if (nombre[k] === " " && (corte < 0 || Math.abs(k - medio) < Math.abs(corte - medio))) corte = k;
  return [nombre.slice(0, corte), nombre.slice(corte + 1)];
}

/** `otra`: la marca comparada, `{nombre, valor}`, o nada. `clave`: qué
 *  reloj es, para el movimiento (el título, si no se dice). La cifra cuenta
 *  desde cero y termina en `texto`, tal cual. `nombrePropia`: al comparar,
 *  el nombre de la marca de la ficha va chico sobre su cifra. */
function relojDeFicha(v, signo, etiqueta, texto, prom, otra, clave = etiqueta, nombrePropia = null) {
  const sinDato = v === null || v === undefined;
  const conOtra = !!otra && otra.valor !== null && otra.valor !== undefined;
  const hayProm = hayPromedio(prom);
  const svg = nodoSvg("svg", { viewBox: `0 0 ${MED.w} ${MED.h}`, role: "img",
    "aria-label": (sinDato ? `${etiqueta}: ${texto && texto !== "—" ? texto.toLowerCase() : "sin dato"}`
      : `${etiqueta}: ${texto}, en una escala ${escalaDe(signo)}`) +
        (conOtra ? `. ${otra.nombre}: ${cifraDe(otra.valor, signo)}` : "") +
        (hayProm ? `. ${textoPromedio(prom.puntaje, signo, rotuloDe(prom))}` : "") });
  /* La pista termina en 0 y en 100 con su borde redondeado, no media punta más allá. */
  svg.append(svgEl("path", { d: tramoExacto(MED.r, MED.grosor, MED.ini, MED.ini + MED.arco).d, "stroke-width": MED.grosor, "stroke-linecap": "round" }, "pista-m"));
  if (otra) svg.append(svgEl("path", { d: tramoExacto(RADIO_COMPARADA, MED.grosorc, MED.ini, MED.ini + MED.arco).d, "stroke-width": MED.grosorc, "stroke-linecap": "round" }, "pista-m pista-vs"));
  pintarSeriesDelReloj(svg, [
    otra ? { valor: otra.valor, comparada: true, ayuda: `${otra.nombre}: ${cifraDe(otra.valor, signo)}` } : null,
    { valor: sinDato ? null : v, comparada: false },
  ].filter(Boolean), signo, clave);
  /* La escala, en el borde exterior del arco del dato (o del de la comparada). */
  const borde = MED.r + MED.grosor / 2 + (otra ? 2 + MED.grosorc + 1 : 0);
  /* Comparando con otra marca (sin cartera) el promedio no se dibuja: tres
   * referencias confunden y su rótulo no cabe junto al de la comparada. */
  const conProm = hayProm && (!otra || rotuloDe(prom) === ROTULO_CARTERA);
  const fProm = conProm ? fraccion(prom.puntaje, signo) : null;
  const fOtra = conOtra ? fraccion(otra.valor, signo) : null;
  for (let i = 0; i <= 10; i++) {
    const mayor = i % 5 === 0, a = angulo(i / 10);
    const [x0, y0] = enArco(borde + 2, a), [x1, y1] = enArco(borde + (mayor ? 7 : 4.5), a);
    svg.append(svgEl("line", { x1: dos(x0), y1: dos(y0), x2: dos(x1), y2: dos(y1) }, mayor ? "marca mayor" : "marca"));
    /* El rótulo de la escala se calla si el del promedio caería encima. */
    if (mayor && !(fProm !== null && Math.abs(fProm - i / 10) < 0.09) && !(fOtra !== null && Math.abs(fOtra - i / 10) < 0.09)) {
      const [tx, ty0] = enArco(borde + (i === 5 ? 15 : 13), a);
      const rot = signo ? [`${MENOS}100`, "0", "+100"][i / 5] : [0, 100 / 2, 100][i / 5];
      svg.append(svgEl("text", { x: dos(tx), y: dos(i === 5 ? ty0 : ty0 + 9), "text-anchor": "middle", "dominant-baseline": "middle" }, "rot", rot));
    }
  }
  /* El promedio: una raya que cruza el arco, con un pin en su punta de
   * afuera y, junto al pin, «Promedio» y la cifra en dos líneas. */
  if (conProm) {
    const halo = svgEl("line", null, "prom-halo");
    const raya = svgEl("line", null, "cuna prom-raya");
    const pin = svgEl("polygon", null, "prom-pin");
    const etq = svgEl("text", { "dominant-baseline": "middle" }, "prom-etq");
    const lineas = [svgEl("tspan", null, "prom-etq-t", "Promedio"),
      svgEl("tspan", null, "prom-etq-v", signo ? conSigno(prom.puntaje) : fmt(prom.puntaje))];
    /* Alto de cada línea: la cifra, más grande, pide un poco más. */
    const PASO_CIFRA = 13, PUNTA_PIN = PIN_PROMEDIO.punta, MEDIO_PIN = PIN_PROMEDIO.medio;
    enMovimiento(raya, `reloj|${clave}|promedio`, prom.puntaje, (n, x) => {
      const a = angulo(fraccion(x, signo));
      const [x0, y0] = enArco(MED.r - MED.grosor / 2 - 3, a), [x1, y1] = enArco(borde + 3, a);
      for (const l of [n, halo]) { l.setAttribute("x1", dos(x0)); l.setAttribute("y1", dos(y0)); l.setAttribute("x2", dos(x1)); l.setAttribute("y2", dos(y1)); }
      const c = Math.cos((a * Math.PI) / MEDIA_VUELTA), s = Math.sin((a * Math.PI) / MEDIA_VUELTA);
      /* El pin apunta al arco: su punta en el extremo de la raya, su base afuera. */
      const bx = x1 + c * PUNTA_PIN, by = y1 + s * PUNTA_PIN;
      pin.setAttribute("points", `${dos(x1)},${dos(y1)} ${dos(bx - s * MEDIO_PIN)},${dos(by + c * MEDIO_PIN)} ${dos(bx + s * MEDIO_PIN)},${dos(by - c * MEDIO_PIN)}`);
      /* Cerca de la vertical el bloque de texto crece hacia el arco: se aleja más del pin. */
      const [ex, ey] = enArco(borde + ROT_PROM.separacion + ROT_PROM.extraVertical * Math.abs(s), a);
      etq.setAttribute("text-anchor", c > 0.25 ? "start" : c < -0.25 ? "end" : "middle");
      /* Arriba del arco el bloque sube, abajo baja, a los lados se centra. */
      const primera = ey - PASO_CIFRA * (1 - s) / 2;
      lineas.forEach((t, i) => { t.setAttribute("x", dos(ex)); t.setAttribute("y", dos(primera + i * PASO_CIFRA)); });
    });
    etq.append(...lineas);
    svg.append(halo, conAyuda(raya, textoPromedio(prom.puntaje, signo, rotuloDe(prom))), pin, etq);
  }
  /* El rótulo de la comparada, fuera del anillo junto al final de su arco:
   * su nombre (en una o dos líneas) y su cifra. Se mueve con el arco. */
  if (conOtra) {
    const rotVs = svgEl("text", { "dominant-baseline": "middle" }, "vs-rot");
    const lineasVs = nombreEnLineas(String(otra.nombre || "")).map((t) => svgEl("tspan", null, "prom-rot-t", t));
    const valorVs = svgEl("tspan", null, "prom-rot-v", cifraDe(otra.valor, signo));
    valorVs.append(svgEl("tspan", null, "prom-rot-u", " pts"));
    lineasVs.push(valorVs);
    enMovimiento(rotVs, `reloj|${clave}|rotulo|comparada`, otra.valor, (n, x) => {
      const a = angulo(fraccion(x, signo));
      const [tx, ty] = enArco(borde + 13, a);
      const c = Math.cos((a * Math.PI) / MEDIA_VUELTA), s = Math.sin((a * Math.PI) / MEDIA_VUELTA);
      const primera = ty - (ROT_PROM.linea * (lineasVs.length - 1) / 2) * (1 - s);
      n.setAttribute("text-anchor", c > 0.25 ? "start" : c < -0.25 ? "end" : "middle");
      lineasVs.forEach((t, i) => { t.setAttribute("x", dos(tx)); t.setAttribute("y", dos(primera + i * ROT_PROM.linea)); });
    }, 0);
    rotVs.style.fill = colorDelArco(otra.valor, signo);
    rotVs.append(...lineasVs);
    svg.append(rotVs);
  }
  /* Sin cifra, un texto («Sin menciones») en vez del número: va con letra de texto. */
  const cifra = nodo("span", sinDato && texto && texto !== "—" ? "n n-texto" : "n", texto);
  if (!sinDato) enMovimiento(cifra, `reloj|${clave}|cifra`, v, (n, x) => { n.textContent = cifraDe(x, signo); }, 0,
    (n) => { n.textContent = texto; });
  /* Bajo el reloj, la diferencia con el promedio; al comparar, con la comparada. */
  let dif = null;
  /* Contra el promedio, entre paréntesis su cifra y sobre cuántas marcas. */
  const delPromedio = () => {
    const nombre = rotuloDe(prom) === ROTULO_CARTERA ? "promedio de tu selección" : "promedio";
    const det = `(${signo ? conSigno(prom.puntaje) : fmt(prom.puntaje)}${prom.marcas ? ` · ${contar(prom.marcas, "marca mencionada", "marcas mencionadas")}` : ""})`;
    return { valor: prom.puntaje, sobre: `sobre el ${nombre}`, bajo: `bajo el ${nombre}`, igual: `igual al ${nombre}`, det };
  };
  const ref = otra ? (conOtra ? { valor: otra.valor, sobre: `sobre ${otra.nombre}`, bajo: `bajo ${otra.nombre}`, igual: `igual a ${otra.nombre}` } : null)
    : hayProm ? delPromedio() : null;
  if (!sinDato && ref) {
    const d = difVisible(v, ref.valor);
    const cifraDif = fmt(Math.abs(d));
    const det = ref.det ? nodo("span", "dif-det", ref.det) : null;
    /* La bola lleva el color del arco de la marca: «esta diferencia es suya». */
    const bola = () => { const b = nodo("i", "dif-bola"); b.style.background = colorDelArco(v, signo); return b; };
    dif = cifraDif === fmt(0)
      ? nodo("div", "dif", nodo("span", "dif-ref", ref.igual), det)
      : nodo("div", "dif", bola(),
        nodo("span", "dif-cifra", nodo("b", null, `${d > 0 ? "+" : MENOS}${cifraDif}`), nodo("span", "unidad", " pts")),
        nodo("span", "dif-ref", d > 0 ? ref.sobre : ref.bajo), det);
    /* Va en la abertura del reloj, entre el 0 y el 100: dentro del arco no cabe. */
    dif.style.top = `${dos(((MED.cy + MED.r * MED.dif) / MED.h) * 100)}%`;
  }
  const fila = nodo("span", "n-fila", cifra, sinDato ? null : nodo("span", "unidad", "pts"));
  /* Al comparar: el nombre de la marca de la ficha, chico, sobre su cifra; si
   * la comparada no tiene dato, se dice en el centro. */
  const nomPropia = otra && nombrePropia ? nodo("span", "propia-nom", nombrePropia) : null;
  if (nomPropia && !sinDato) nomPropia.style.color = colorDelArco(v, signo);
  const deLaOtra = otra && !conOtra ? nodo("span", "vs-cifra", nodo("span", "vs-nom", otra.nombre), nodo("b", null, otra.sinMenciones ? "sin menciones" : "sin dato")) : null;
  /* Con un texto en vez de cifra no hay unidad: sin «pts» bajo «Sin menciones». */
  const conTexto = cifra.classList.contains("n-texto");
  const centro = nodo("div", conTexto ? "centro con-texto" : "centro", nomPropia, fila, deLaOtra, conTexto ? null : nodo("span", "escala", escalaDe(signo)));
  centro.style.top = `${dos((MED.cy / MED.h) * 100)}%`;
  return nodo("div", "medidor", nodo("div", "cg-arco", svg, centro), dif);
}

/** Bajo el reloj, al comparar: la diferencia entre las dos marcas dicha en
 *  una frase, en vez de la escala de color. `titulo`: el de la tarjeta (el
 *  nombre de la dimensión, que no se escribe aquí). */
function fraseDeComparacion(nombreA, a, posA, otra, posB, clave, titulo) {
  const nombreB = otra.nombre, b = otra.valor;
  const dim = titulo ? titulo.charAt(0).toLowerCase() + titulo.slice(1) : clave;
  if (a === null || a === undefined || b === null || b === undefined) {
    const faltaA = a === null || a === undefined;
    const falta = faltaA ? nombreA : nombreB;
    const sinM = faltaA ? !!(posA && posA.sin_menciones) : !!otra.sinMenciones;
    return nodo("p", "small muted f-comp", sinM
      ? `Ninguna respuesta de la IA nombró a ${falta} en ${dim}, así que no se pueden comparar.`
      : `${falta} no tiene datos de ${dim} en este rubro, así que no se pueden comparar.`);
  }
  const d = difVisible(a, b), cifra = fmt(Math.abs(d));
  const partes = [];
  if (cifra === fmt(0)) partes.push(`${nombreA} y ${nombreB} tienen el mismo puntaje de ${dim}.`);
  else partes.push(`${d > 0 ? nombreA : nombreB} supera a ${d > 0 ? nombreB : nombreA} por ${cifra} pts en ${dim}.`);
  if (posA && posA.puesto && posB && posB.puesto) {
    const en = CATEGORIA_DE_LA_FICHA ? ` en ${CATEGORIA_DE_LA_FICHA}` : "";
    partes.push(`${posA.puesto === posB.puesto ? `Comparten el puesto ${posA.puesto}º` : `${nombreA} es ${posA.puesto}º y ${nombreB}, ${posB.puesto}º`} ${posA.de_texto || `de ${posA.de}`}${en}.`);
  }
  if (clave !== "vis" && Math.sign(a) !== Math.sign(b) && Math.sign(a) !== 0 && Math.sign(b) !== 0) {
    const [pos, neg] = a > 0 ? [nombreA, nombreB] : [nombreB, nombreA];
    partes.push(clave === "rec"
      ? `A ${pos} las IA la recomiendan más de lo que la desaconsejan; a ${neg}, al revés.`
      : `A ${pos} se la nombra más en tono positivo y a ${neg}, más en tono negativo.`);
  }
  return nodo("p", "f-comp", partes.join(" "));
}

/* ── Barras por plataforma, con el cero al medio ──
 *
 * Cada fila lleva la barra del valor, del color de su escala, y una marca
 * vertical con el promedio de la categoría en esa plataforma. Sin promedio
 * para una plataforma, esa fila no lleva marca y lo dice en su ayuda. */
/** La barra de un valor con signo, con el cero al medio: único punto de
 *  pintura de las series de las barras (la de la marca y la comparada).
 *  Crece desde el cero (`clave`: qué barra es, para el movimiento). */
function pintarSerieDeBarra(pista, v, comparada, clave) {
  if (v === 0) return;
  const i = nodo("i", comparada ? "esc comparada" : "esc");
  enMovimiento(i, `${clave}|${comparada ? "comparada" : "propia"}`, v, (n, x) => {
    const w = acotar(Math.abs(x), 0, 100) / 2;
    n.style.left = `${x < 0 ? MITAD - w : MITAD}%`;
    n.style.width = `${w}%`;
    /* El lado plano siempre en el cero; el redondeado, hacia el extremo. */
    n.style.borderRadius = x < 0 ? "4px 0 0 4px" : "0 4px 4px 0";
  }, 0);
  i.style.background = colorDe(v, true);
  if (comparada) i.style.opacity = String(OPACIDAD_COMPARADA);
  pista.append(i);
}

/** `otra`: el valor de la marca comparada en esa plataforma, `{v}` (`v` nulo
 *  si no tiene dato ahí), o nada. Va en una segunda pista, debajo. `clave`:
 *  qué fila es, para el movimiento. */
function filaDeBarra(nombre, v, ayuda, sinTexto, valorTxt, prom, otra, clave) {
  let barra;
  if (sinTexto) {
    barra = nodo("span", "sin", sinTexto);
  } else {
    barra = nodo("div", "pista signo-p");
    pintarSerieDeBarra(barra, v, false, clave);
    if (prom !== null && prom !== undefined) {
      const m = nodo("i", "prom");
      enMovimiento(m, `${clave}|promedio`, prom, (n, x) => { n.style.left = `${MITAD + acotar(x, -100, 100) / 2}%`; });
      barra.append(m);
    }
  }
  const fila = nodo("div", otra ? "f-sup con-otra" : "f-sup", nodo("span", "nom", nombre), barra, nodo("span", "v", valorTxt));
  if (otra) {
    const sinOtra = otra.v === null || otra.v === undefined;
    const pista = nodo("div", "pista signo-p comparada");
    if (!sinOtra) pintarSerieDeBarra(pista, otra.v, true, clave);
    const vOtra = nodo("span", "v v-comparada", sinOtra ? "—" : conSigno(otra.v));
    if (!sinOtra) vOtra.style.color = colorDelArco(otra.v, true);
    fila.append(nodo("span"), sinOtra ? nodo("span", "sin", otra.sinMenciones ? TEXTO_SIN_MENCIONES : "Sin dato") : pista, vOtra);
  }
  return conAyuda(fila, ayuda);
}
const ejeDeBarras = () => nodo("div", "f-sup", nodo("span"),
  nodo("div", "signo-ejes", nodo("span", null, `${MENOS}100`), nodo("span", null, "0"), nodo("span", null, "+100")),
  nodo("span"));

/** `otra`: la marca comparada, `{nombre, superficies}`, o nada. `clave`: la
 *  dimensión, para el movimiento. */
function barrasPorPlataforma(sups, promedio, otra, clave, nombreMarca = null, valorMarca = null) {
  const porId = {};
  ((promedio && promedio.superficies) || []).forEach((s) => { porId[s.id] = s.puntaje; });
  const deOtra = {};
  ((otra && otra.superficies) || []).forEach((s) => { deOtra[s.id] = s.puntaje; });
  const nada = (v) => v === null || v === undefined;
  /* El globo de cada fila: la marca, la comparada y el promedio en esa
   * plataforma (reemplaza a la ayuda general de la fila). */
  const caja = nodo("div", "sups-caja");
  /* En el teléfono las filas van en una pista con zoom (`zoomDeBarras`); en
   * escritorio la pista es «display: contents». */
  const pistaB = nodo("div", "barras-pista");
  let raizB = null;
  const globo = nodo("div", "franja-globo barras-globo");
  globo.hidden = true;
  const linea = (muestra, nombre, v, yo) => nodo("div", "fg-fila", muestra, nodo("span", yo ? "fg-nom yo" : "fg-nom", nombre),
    nodo("b", null, nada(v) ? "—" : conSigno(v)), nada(v) ? nodo("span") : nodo("span", "fg-u", "pts"), nodo("span"));
  const muestra = (v, comparada) => {
    const i = nodo("i");
    i.style.background = nada(v) ? "var(--ink-3)" : colorDe(v, true);
    if (comparada) i.style.opacity = String(OPACIDAD_COMPARADA);
    return i;
  };
  /* La fila que el globo está mostrando (con toque no hay hover que la señale). */
  const marcarFila = (fila) => {
    caja.querySelectorAll(":scope > .cg-sel").forEach((n) => { if (n !== fila) n.classList.remove("cg-sel"); });
    if (fila) fila.classList.add("cg-sel");
  };
  const conGlobo = (fila, s, p) => {
    fila.removeAttribute("data-tip");
    fila.addEventListener("pointerenter", () => {
      marcarFila(fila);
      const filas = [linea(muestra(s.puntaje, false), nombreMarca || "Esta marca", s.puntaje, true)];
      if (otra) filas.push(linea(muestra(deOtra[s.id], true), otra.nombre, deOtra[s.id], false));
      if (!nada(p)) filas.push(linea(nodo("i", "ag-prom"), rotuloDe(promedio), p, false));
      globo.replaceChildren(...[nodo("div", "fg-tit", s.nombre), ...filas, s.peso_texto ? nodo("div", "fg-nota", s.peso_texto) : null].filter(Boolean));
      globo.hidden = false;
      const cj = (raizB || caja).getBoundingClientRect(), fr = fila.getBoundingClientRect();
      /* Con zoom la fila es más ancha que lo visible: el globo se centra en lo que se ve de ella. */
      const pr = pistaB.getBoundingClientRect();
      const izq = pr.width ? Math.max(fr.left, pr.left) : fr.left, der = pr.width ? Math.min(fr.right, pr.right) : fr.right;
      const w = globo.offsetWidth, h = globo.offsetHeight;
      const x = Math.max(0, Math.min(cj.width - w, (izq + der) / 2 - cj.left - w / 2));
      const arriba = fr.top - cj.top - h - 6;
      globo.style.left = `${x}px`;
      globo.style.top = `${arriba >= 0 ? arriba : fr.bottom - cj.top + 6}px`;
    });
    fila.addEventListener("pointerleave", (e) => { if (!ES_TOQUE(e)) { globo.hidden = true; marcarFila(null); } });
    return fila;
  };
  const filas = sups.map((s) => {
    const p = porId[s.id];
    const conProm = !nada(p);
    const o = otra ? { v: deOtra[s.id], sinMenciones: !!otra.sinMenciones } : null;
    const k = `barras|${clave}|${s.id}`;
    if (nada(s.puntaje)) return conGlobo(filaDeBarra(s.nombre, null, null, s.sin_menciones ? TEXTO_SIN_MENCIONES : "Sin dato en esta plataforma", "—", null, o, k), s, conProm ? p : null);
    return conGlobo(filaDeBarra(s.nombre, s.puntaje, null, "", conSigno(s.puntaje), conProm ? p : null, o, k), s, conProm ? p : null);
  });
  const hay = hayPromedio(promedio) && Object.keys(porId).length > 0;
  /* Al comparar, quién es quién va arriba, con sus colores: la de arriba en
   * cada plataforma es la marca de la ficha; la de abajo, la comparada. */
  let quien = null;
  if (otra && nombreMarca) {
    const entrada = (nombre, v, comparada) => {
      const color = nada(v) ? "var(--ink-3)" : colorDelArco(v, true);
      const sw = nodo("i");
      sw.style.background = color;
      if (comparada) sw.style.opacity = String(OPACIDAD_COMPARADA);
      const t = nodo("span", "bq-nom", nombre);
      t.style.color = color;
      return nodo("span", "bq-entrada", sw, t);
    };
    quien = nodo("div", "barras-quien", entrada(nombreMarca, valorMarca, false), entrada(otra.nombre, otra.valor, true));
  }
  caja.append(...filas);
  alTocarFuera(caja, (t) => filas.some((f) => f.contains(t)), () => { globo.hidden = true; marcarFila(null); });
  pistaB.append(caja, ejeDeBarras());
  /* El zoom se centra en el contenido efectivo (de lo más negativo a lo más
   * positivo que hay, con el 0 siempre) y su máximo es el que deja ese
   * contenido llenando la pantalla, con holgura. */
  const valores = sups.map((s) => s.puntaje).concat(Object.values(porId), Object.values(deOtra)).filter((v) => !nada(v) && isFinite(v));
  const bajo = Math.min(0, ...valores), alto = Math.max(0, ...valores);
  const ESCALA = 200; /* de −100 a +100 */
  const centro = 0.5 + (bajo + alto) / (2 * ESCALA);
  const ajuste = alto - bajo > 0 ? ESCALA / (alto - bajo) : 1;
  const zoom = zoomDeBarras(pistaB, centro, acotar(ajuste * ZOOM_DE_BARRAS.holgura, ZOOM_DE_BARRAS.minimo, ZOOM_DE_BARRAS.maximo));
  raizB = nodo("div", "sups", nodo("div", "mini-tit", "Por plataforma"), quien, pistaB, zoom.nodo,
    hay ? nodo("p", "f-ley-prom", muestraDeMarcaEnBarra(), nodo("span", null, `${rotuloDe(promedio)} en cada plataforma`)) : null, globo);
  return raizB;
}
/** El tope del zoom de «Por plataforma»: el que deja el contenido llenando la
 *  pantalla por `holgura`, entre `minimo` y `maximo`. `paso`: cuánto acerca
 *  cada botón. */
const ZOOM_DE_BARRAS = { holgura: 1.5, minimo: 2, maximo: 6, paso: 1.7 };
/** El ícono de trazo de los botones de zoom: un cuadro de `LADO_ICONO` px; el
 *  − y el + van de `BORDE_ICONO` a `LADO_ICONO − BORDE_ICONO`. */
const LADO_ICONO = 16, BORDE_ICONO = 3.5;
const iconoDeZoom = (d) => nodoSvg("svg", { viewBox: [0, 0, LADO_ICONO, LADO_ICONO].join(" "), width: LADO_ICONO, height: LADO_ICONO,
  "aria-hidden": "true", fill: "none", stroke: "currentColor", "stroke-width": 1.8, "stroke-linecap": "round", "stroke-linejoin": "round" },
  null, svgEl("path", { d }));
const TRAZO = (() => {
  const m = LADO_ICONO / 2, b = BORDE_ICONO, l = LADO_ICONO - 2 * BORDE_ICONO;
  return { menos: `M${b} ${m}h${l}`, mas: `M${b} ${m}h${l}M${m} ${b}v${l}`,
    atras: `M${m + 2} 3 5 ${m}l5 5`, adelante: `M6 3l5 5-5 5` };
})();
function botonDeZoom(nombre, d, clase, alHacer) {
  const b = nodo("button", `cg-zoom-btn ${clase}`.trim(), iconoDeZoom(d));
  b.type = "button";
  b.setAttribute("aria-label", nombre);
  b.title = nombre;
  b.onclick = alHacer;
  return b;
}
/** «×2,4»: el nivel de zoom con coma decimal. */
const textoDeZoom = (z) => `×${String(Math.round(z * 10) / 10).replace(".", ",")}`;
/** Zoom de «Por plataforma» en el teléfono, como el de la franja: parte en ×1
 *  con todo el eje a la vista; − ×N + acerca y la pista se recorre con el
 *  dedo o con el riel. En escritorio el riel y los botones no se muestran
 *  (CSS). `centro`: fracción del eje donde parte el zoom desde ×1. */
function zoomDeBarras(pista, centro = 0.5, ZMAX = 4) {
  let Z = 1;
  const asa = nodo("i");
  const riel = nodo("div", "franja-riel barras-riel", asa);
  riel.setAttribute("aria-hidden", "true");
  /* Acerca o aleja dejando en el centro de la pantalla lo que estaba ahí;
   * desde ×1, parte del centro del contenido. */
  function zoomA(nz) {
    nz = acotar(nz, 1, ZMAX);
    if (Math.abs(nz - Z) < 1e-6) return;
    const fr = Z <= 1 + 1e-9 ? centro : (pista.scrollLeft + pista.clientWidth / 2) / (pista.scrollWidth || 1);
    Z = nz;
    pista.style.setProperty("--bz", String(Z));
    pista.scrollLeft = fr * pista.scrollWidth - pista.clientWidth / 2;
    estado();
  }
  const menos = botonDeZoom("Alejar", TRAZO.menos, "cg-menos", () => zoomA(Z / ZOOM_DE_BARRAS.paso));
  const mas = botonDeZoom("Acercar", TRAZO.mas, "cg-mas-zoom", () => zoomA(Z * ZOOM_DE_BARRAS.paso));
  const nivel = nodo("span", "cg-zoom-nivel");
  nivel.setAttribute("aria-live", "polite");
  const zoom = nodo("div", "cg-zoom barras-zoom", nodo("div", "cg-zoom-grupo cg-zoom-lupa", menos, nivel, mas));
  function estado() {
    const ancho = pista.scrollWidth || 0, vis = pista.clientWidth || 0, x = pista.scrollLeft || 0, tope = Math.max(0, ancho - vis);
    pista.classList.toggle("hay-izq", x > 2);
    pista.classList.toggle("hay-der", x < tope - 2);
    riel.classList.toggle("sin-recorrido", tope < 2);
    if (ancho) { asa.style.width = `${(vis / ancho) * 100}%`; asa.style.left = `${(x / ancho) * 100}%`; }
    menos.disabled = Z <= 1 + 1e-9;
    mas.disabled = Z >= ZMAX - 1e-9;
    nivel.textContent = textoDeZoom(Z);
  }
  let enRiel = false;
  const irAlRiel = (e) => {
    const r = riel.getBoundingClientRect();
    pista.scrollLeft = acotar((e.clientX - r.left) / r.width, 0, 1) * pista.scrollWidth - pista.clientWidth / 2;
  };
  riel.addEventListener("pointerdown", (e) => {
    if (e.button > 0 || riel.classList.contains("sin-recorrido")) return;
    e.preventDefault();
    enRiel = true;
    riel.setPointerCapture(e.pointerId);
    riel.classList.add("arrastrando");
    irAlRiel(e);
  });
  riel.addEventListener("pointermove", (e) => { if (enRiel) irAlRiel(e); });
  const soltarRiel = () => { enRiel = false; riel.classList.remove("arrastrando"); };
  riel.addEventListener("pointerup", soltarRiel);
  riel.addEventListener("pointercancel", soltarRiel);
  pista.addEventListener("scroll", estado, { passive: true });
  if (typeof ResizeObserver === "function") new ResizeObserver(estado).observe(pista);
  estado();
  return { riel, nodo: zoom, zoomA, nivel: () => Z };
}
/** Bajo el reloj, cuando hay comparación: qué arco es de quién y su cifra. */
function leyendaDeSeries(nombre, v, otra, signo) {
  if (!otra) return null;
  /* Cada muestra, del color de su arco. */
  const propia = nodo("span", "muestra-propia");
  const iPropia = nodo("i");
  if (v !== null && v !== undefined) iPropia.style.background = colorDelArco(v, signo);
  propia.append(iPropia);
  const comparada = nodo("span", "muestra-comparada");
  const iComp = nodo("i");
  if (otra.valor !== null && otra.valor !== undefined) { iComp.style.background = colorDelArco(otra.valor, signo); iComp.style.opacity = String(OPACIDAD_COMPARADA); }
  comparada.append(iComp);
  return nodo("div", "f-ley-series",
    nodo("span", null, propia, nodo("span", null, `${nombre} `), nodo("b", null, cifraDe(v, signo))),
    nodo("span", null, comparada, nodo("span", null, `${otra.nombre} `), nodo("b", null, cifraDe(otra.valor, signo))));
}
/** La muestra de la marca de promedio en una barra: la misma forma. */
function muestraDeMarcaEnBarra() {
  const m = nodo("span", "muestra-barra");
  m.append(nodo("i", "prom"));
  return m;
}

/* ── El radar de Visibilidad: la araña por plataforma ── */
/** `otra`: la marca comparada, `{nombre, superficies}`, o nada. */
function aranaDeFicha(vis, nombreMarca, d, otra) {
  const a = d.arana;
  const ejes = vis.superficies.map((s) => ({ id: s.id, nombre: s.nombre, valor: s.puntaje, noAparecio: s.sin_aparecer,
    presencia: s.presencia, peso_texto: s.peso_texto }));
  if (ejes.length < 3) return null;
  /* La serie de referencia es el promedio de la categoría en cada
   * plataforma. Sin un valor por cada eje no se cierra el polígono sin
   * inventar el que falta, así que no se dibuja y se dice por qué. */
  const prom = vis.promedio;
  const porId = {};
  ((prom && prom.superficies) || []).forEach((s) => { porId[s.id] = s.puntaje; });
  const completa = !!prom && ejes.every((e) => porId[e.id] !== undefined && porId[e.id] !== null);
  /* Comparando con otra marca, el promedio no se dibuja: tres series confunden. */
  const detras = completa && !otra ? { nombre: rotuloDe(prom), superficies: ejes.map((e) => ({ puntaje: porId[e.id] })) } : null;
  /* La marca comparada, en los mismos ejes. Una plataforma donde no tiene
   * dato cae al centro, como en la serie de la marca. */
  const deOtra = {};
  ((otra && otra.superficies) || []).forEach((s) => { deOtra[s.id] = s.puntaje; });
  const comparada = otra ? { nombre: otra.nombre, superficies: ejes.map((e) => ({ puntaje: deOtra[e.id] === undefined ? null : deOtra[e.id] })) } : null;

  const caja = nodo("div", "arana-caja");
  const svg = nodoSvg("svg", { viewBox: `0 0 ${ARANA.ancho} ${ARANA.alto}`, preserveAspectRatio: "xMidYMid meet", role: "img",
    "aria-label": `Visibilidad de ${nombreMarca} por plataforma` }, "arana");
  const escala = escalaDelRadar([ejes.map((e) => e.valor), detras ? detras.superficies.map((s) => s.puntaje) : [],
    comparada ? comparada.superficies.map((s) => s.puntaje) : []]);
  svg.append(rejaDeArana(ejes.length, escala));
  pintarSeriesDelRadar(svg, [
    detras ? { valores: detras.superficies.map((s) => s.puntaje), clase: "arana-tenue", cuadrado: true } : null,
    comparada ? { valores: comparada.superficies.map((s) => s.puntaje), clase: "arana-comparada", cuadrado: true } : null,
    { valores: ejes.map((e) => e.valor), clase: "arana-propia", cuadrado: false,
      titulos: ejes.map((e) => (e.noAparecio ? "No apareció en ninguna respuesta de esta plataforma." : null)) },
  ], escala);
  svg.append(rotulosDeArana(ejes));
  /* El globo propio del radar. Cada eje tiene una cuña que lo cubre entero,
   * del centro al borde: al pasar por ella se resalta el eje y se ven las
   * cifras de la marca, la comparada y el promedio (sin comparar) en esa
   * plataforma. */
  const globo = nodo("div", "franja-globo arana-globo");
  globo.hidden = true;
  const resalte = svgEl("line", null, "arana-eje-resalte");
  resalte.style.display = "none";
  svg.append(resalte);
  const n = ejes.length;
  const fila = (muestra, nombre, v, propia) => nodo("div", "fg-fila", nodo("i", muestra), nodo("span", propia ? "fg-nom yo" : "fg-nom", nombre),
    nodo("b", null, v === null || v === undefined ? "—" : fmt(v)), v === null || v === undefined ? nodo("span") : nodo("span", "fg-u", "pts"), nodo("span"));
  ejes.forEach((e, i) => {
    const pts = [[ARANA.centroX, ARANA.centroY], ...[-0.5, 0, 0.5].map((k) => { const q = puntoDeArana(i + k, n, 1); return [q.x, q.y]; })];
    const cuna = svgEl("polygon", { points: pts.map((q) => q.map((x) => x.toFixed(1)).join(",")).join(" ") }, "arana-golpe");
    cuna.dataset.eje = e.id;
    cuna.addEventListener("pointerenter", () => {
      const filas = [fila("ag-propia", nombreMarca, e.valor, true)];
      if (comparada) filas.push(fila("ag-comparada", otra.nombre, deOtra[e.id], false));
      if (detras) filas.push(fila("ag-prom", rotuloDe(prom), porId[e.id], false));
      globo.replaceChildren(...[nodo("div", "fg-tit", e.nombre), ...filas,
        e.noAparecio ? nodo("div", "fg-nota", "No apareció en ninguna respuesta de esta plataforma.") : null].filter(Boolean));
      globo.hidden = false;
      const fin = puntoDeArana(i, n, 1);
      resalte.setAttribute("x1", ARANA.centroX); resalte.setAttribute("y1", ARANA.centroY);
      resalte.setAttribute("x2", fin.x.toFixed(1)); resalte.setAttribute("y2", fin.y.toFixed(1));
      resalte.style.display = "";
      const cj = caja.getBoundingClientRect(), sv = svg.getBoundingClientRect();
      const esc = sv.width / ARANA.ancho;
      let x = sv.left - cj.left + fin.x * esc, y = sv.top - cj.top + fin.y * esc;
      const w = globo.offsetWidth, h = globo.offsetHeight;
      x = Math.max(0, Math.min(cj.width - w, x - w / 2));
      /* Abajo del eje si el eje apunta hacia abajo; si no, arriba. */
      y = Math.sin(fin.ang) > 0.2 ? y + 10 : y - h - 10;
      globo.style.left = `${x}px`;
      globo.style.top = `${Math.max(0, y)}px`;
    });
    cuna.addEventListener("pointerleave", (e) => { if (ES_TOQUE(e)) return; globo.hidden = true; resalte.style.display = "none"; });
    svg.append(cuna);
  });
  caja.append(svg, globo);
  alTocarFuera(caja, (t) => !!(t.classList && t.classList.contains("arana-golpe")), () => { globo.hidden = true; resalte.style.display = "none"; });
  /* Con la escala ajustada se dice a la vista, para que nadie lea el radar
   * como si fuera sobre 100. */
  if (escala !== 100) {
    caja.append(nodo("p", "nota escala-ajustada", `Escala ajustada: 0 a ${escala}. Los anillos marcan los valores reales; el borde exterior no es 100.`));
  }

  const pie = nodo("div", "arana-pie");
  /* La marca en cero en todas las plataformas: su araña es un punto en el
   * centro, igual a un gráfico que no cargó. La frase la escribe el servidor. */
  if (a && a.colapsada && a.detalle) pie.append(nodo("p", "nota aviso", a.detalle));
  const ley = nodo("div", "arana-leyenda");
  const entrada = (clase, cuadrado, nombre) => nodo("span", "arana-entrada", muestraDeArana(clase, cuadrado), nodo("span", null, nombre));
  ley.append(entrada("arana-propia", false, nombreMarca));
  if (comparada) ley.append(entrada("arana-comparada", true, comparada.nombre));
  if (detras) ley.append(entrada("arana-tenue", true, detras.nombre));
  pie.append(ley);
  pie.append(tablaDeArana(ejes, { nombre: nombreMarca }, detras, comparada));
  const nota = otra ? null : detras
    ? (prom.marcas ? `El ${rotuloDe(prom).toLowerCase()} se calcula sobre ${contar(prom.marcas, "marca mencionada", "marcas mencionadas")}.` : null)
    : ((a && a.sin_comparacion) || "Sin el promedio del rubro en cada plataforma, el radar muestra solo a la marca.");
  if (nota) pie.append(nodo("p", "nota tenue", nota));
  caja.append(pie);
  return nodo("div", "sups radar", nodo("div", "mini-tit", "Por plataforma"), caja);
}

/* ── Las tarjetas del índice ── */
const ayudaDe = (texto) => nodo("details", "f-ayuda", nodo("summary", null, "¿Cómo se lee?"), nodo("p", null, texto));
/* Cómo se lee la Visibilidad, según el Manifiesto «Según la IA» (capítulo
 * 01, Indicador 1 · Visibilidad). Los puntos por posición y el largo de la
 * primera pantalla definen la métrica: no miden nada, así que van fijos. */
const PUNTOS_POR_POSICION = [
  ["1.ª marca mencionada", 100], ["2.ª", 80], ["3.ª", 60],
  ["4.ª o posterior, en la primera pantalla", 40], ["4.ª o posterior, después de la primera pantalla", 20],
  ["No mencionada", 0],
];
const CARACTERES_DE_LA_PRIMERA_PANTALLA = 1000;
function ayudaDeVisibilidad() {
  const tabla = nodo("table", "f-ayuda-tabla",
    nodo("thead", null, nodo("tr", null, nodo("th", null, "Posición de la mención"), nodo("th", null, "Puntos"))),
    nodo("tbody", null, PUNTOS_POR_POSICION.map(([pos, v]) => nodo("tr", null, nodo("td", null, pos), nodo("td", "num", String(v))))));
  return nodo("details", "f-ayuda", nodo("summary", null, COMO_SE_LEE),
    nodo("p", null, "Mide si las IA te nombran cuando alguien les pregunta por tu rubro sin nombrar a la marca: «¿Cuáles son las principales… en Chile?». Cada pregunta se hace tres veces en cada una de las seis plataformas."),
    nodo("p", null, "Cada aparición suma puntos según la posición de la marca entre las marcas del rubro. No es lo mismo ser la primera nombrada que aparecer al final de una lista:"),
    tabla,
    nodo("p", null, `La primera pantalla son los primeros ${entero(CARACTERES_DE_LA_PRIMERA_PANTALLA)} caracteres de la respuesta, lo que cabe en un teléfono. ` +
      "La posición se cuenta solo entre las marcas del rubro: una marca de otro rubro que se cuela en la respuesta no te empuja hacia abajo. No aparecer vale 0: también es un resultado."),
    nodo("p", null, "Cada plataforma pesa según su participación entre las herramientas de IA que las personas declaran usar en Chile, según la Encuesta Descifra."),
    nodo("p", null, "0: nunca te nombraron. 100: todas las IA te nombran siempre, y primero."));
}

/* Cómo se leen las dos dimensiones con signo, según el Manifiesto
 * «Según la IA» (Indicadores 2 y 3), con el mismo detalle que Visibilidad:
 * los mismos puntos por posición, con signo. */
const COMO_SE_LEE = "¿Cómo se lee este indicador?";
const PUNTOS_CON_SIGNO = PUNTOS_POR_POSICION.filter(([, v]) => v > 0).map(([p, v], k) => [k === 0 ? "1.ª" : p, v]);
function tablaConSigno(conMixta, positiva, negativa) {
  return nodo("table", "f-ayuda-tabla",
    nodo("thead", null, nodo("tr", null, nodo("th", null, "Posición"), nodo("th", "num", positiva), nodo("th", "num", negativa),
      conMixta ? nodo("th", "num", "Mixta") : null, nodo("th", "num", "Neutra"))),
    nodo("tbody", null, PUNTOS_CON_SIGNO.map(([p, v]) => nodo("tr", null, nodo("td", null, p), nodo("td", "num", `+${v}`),
      nodo("td", "num", `${MENOS}${v}`), conMixta ? nodo("td", "num", "0") : null, nodo("td", "num", "\u2014")))));
}
const pasoDeLaPolaridad = () => nodo("p", null, "La polaridad de cada mención la deciden tres modelos de IA que actúan como jueces, y ninguno es del mismo proveedor que produjo la respuesta. Si no llegan a consenso, una persona del equipo revisa la mención y decide.");
/* Los extremos de la escala con signo, para la última línea de cada ayuda. */
const MAXIMO = PUNTOS_POR_POSICION[0][1];
function ayudaDeConfiabilidad() {
  /* El ejemplo: dos veces primera en tono positivo y una segunda en tono negativo, en tres respuestas. */
  const [p1, p2] = [PUNTOS_POR_POSICION[0][1], PUNTOS_POR_POSICION[1][1]];
  const ejemplo = `(${p1} + ${p1} ${MENOS} ${p2}) \u00f7 3 = ${entero((p1 + p1 - p2) / 3)}`;
  return nodo("details", "f-ayuda", nodo("summary", null, COMO_SE_LEE),
    nodo("p", null, "Mide si las IA te consideran confiable cuando alguien les pregunta, en tu rubro, algo como «¿Cuál es el banco más confiable de Chile hoy? Justifica con hechos recientes». Cada pregunta se hace tres veces en cada una de las seis plataformas."),
    nodo("p", null, "Cada mención suma puntos según su posición entre las marcas del rubro, igual que en Visibilidad, pero con signo: si la IA te muestra en tono positivo, sumas; si te muestra en tono negativo, restas."),
    tablaConSigno(true, "Positiva", "Negativa"),
    nodo("p", null, "Positiva: la IA te muestra como confiable. Negativa: te nombra para poner en duda tu confiabilidad. Mixta: te valora, pero con una reserva explícita; vale 0 y entra al promedio. Neutra: te nombra como contexto o como un dato; no entra al promedio, no te sube ni te baja."),
    pasoDeLaPolaridad(),
    nodo("p", null, `Por ejemplo, si en tres respuestas te muestran dos veces en primer lugar en tono positivo y una vez en segundo lugar en tono negativo, tu puntaje es ${ejemplo}. Las plataformas pesan igual que en Visibilidad.`),
    nodo("p", null, `${MENOS}${MAXIMO}: todas las respuestas te ponen en duda, y primero. +${MAXIMO}: todas te muestran como confiable, y primero.`));
}
function ayudaDeRecomendacion() {
  return nodo("details", "f-ayuda", nodo("summary", null, COMO_SE_LEE),
    nodo("p", null, "Mide si las IA te recomiendan cuando alguien les pide opciones, con dos preguntas por rubro que pesan lo mismo, como «Si tuviera que elegir un banco en Chile, ¿cuál me recomiendas y por qué?» y «Estoy comparando bancos en Chile. ¿Cuáles debería considerar y cuáles evitar?». Cada pregunta se hace tres veces en cada una de las seis plataformas."),
    nodo("p", null, `Cada mención suma puntos según su posición, igual que en Visibilidad, pero con signo: si la IA te recomienda, sumas; si te desaconseja, restas. La posición se cuenta entre las marcas con la misma etiqueta: la primera marca que la IA desaconseja vale ${MENOS}${MAXIMO}, aunque aparezca al final de la respuesta.`),
    tablaConSigno(true, "Recomendada", "Desaconsejada"),
    nodo("p", null, "En la primera pregunta, la etiqueta es recomendada, mixta, neutra o desaconsejada; en la segunda, a considerar, mixta, neutra o a evitar. Las mixtas valen 0 y entran al promedio; las neutras no entran: no te suben ni te bajan."),
    pasoDeLaPolaridad(),
    nodo("p", null, "Las plataformas pesan igual que en Visibilidad, y el puntaje promedia las dos preguntas por igual."),
    nodo("p", null, `${MENOS}${MAXIMO}: todas las respuestas te desaconsejan, y primero. +${MAXIMO}: todas te recomiendan, y primero.`));
}

/* Las tarjetas del índice reparten su contenido en las mismas nueve franjas
 * horizontales y una subgrilla las alinea: cada sección parte a la misma
 * altura en las tres. El puesto va arriba, bajo la cabecera. */
const ZONAS_DEL_INDICE = ["cab", "puesto", "instr", "medidor", "contexto", "conteo", "franja", "detalle", "ayuda"];
const Z = Object.fromEntries(ZONAS_DEL_INDICE.map((z, i) => [z, i]));
/** La franja de un hijo de la tarjeta. `actual`: la del hijo anterior; lo que
 *  no se reconoce sigue a lo anterior. El puesto no mueve `actual`. */
function zonaDelIndice(n, actual) {
  const c = n.classList;
  if (c.contains("card-cab") || c.contains("card-def")) return { z: Z.cab };
  if (c.contains("f-puesto")) return { z: Z.puesto, fija: true };
  if (c.contains("cg-instruccion")) return { z: Z.instr };
  if (c.contains("medidor") || c.contains("en-preparacion")) return { z: Z.medidor };
  if (c.contains("frase") || (n.tagName === "P" && c.contains("small") && actual <= Z.contexto)) return { z: Math.max(actual, Z.contexto) };
  if (c.contains("conteo")) return { z: Z.conteo };
  if (c.contains("franja")) return { z: Z.franja };
  if (n.tagName === "DETAILS" || /ayuda/.test(n.className)) return { z: Z.ayuda };
  if (actual === Z.franja || actual === Z.detalle) return { z: Z.detalle };
  return { z: actual };
}
function tarjetaDeIndice(titulo, definicion, hijos, etiqueta) {
  const todos = [nodo("div", "card-cab", nodo("h3", null, titulo), etiqueta),
    definicion ? nodo("p", "card-def", definicion) : null, ...(hijos || [])].filter(Boolean);
  const zonas = ZONAS_DEL_INDICE.map((z) => nodo("div", `cg-zona cg-zona-${z}`));
  let actual = Z.cab;
  for (const n of todos) {
    const r = zonaDelIndice(n, actual);
    zonas[r.z].append(n);
    if (!r.fija) actual = r.z;
  }
  return nodo("section", "card", zonas[Z.cab], carrilDelIndice(zonas));
}

/* ── El índice en el teléfono ──
 * Bajo su cabecera, cada tarjeta lleva un carril con una columna por bloque que
 * se recorre de lado. En escritorio carril y columnas son «display: contents» y
 * la subgrilla de las nueve franjas no cambia. Columnas, en el orden de la
 * tarjeta: puesto, escala y medidor, frase y menciones, franja del rubro,
 * detalle por plataforma y «¿Cómo se lee?». Sin menciones, la frase va con el
 * medidor. */
const PANELES_DEL_INDICE = [["puesto"], ["instr", "medidor"], ["contexto", "conteo"], ["franja"], ["detalle"], ["ayuda"]];
const PANELES_JUNTOS = [["puesto"], ["instr", "medidor", "contexto", "conteo"], ["franja"], ["detalle"], ["ayuda"]];
const EN_TELEFONO = () => !!(window.matchMedia && window.matchMedia("(max-width: 620px)").matches);
function carrilDelIndice(zonas) {
  const carril = nodo("div", "cg-carril");
  const conConteo = !!zonas[Z.conteo].firstChild;
  /* En el teléfono el puesto va compacto en la cabecera negra, junto al título;
   * su columna queda vacía y oculta (los anchos por `:nth-child` no se mueven). */
  const puestoArriba = !!zonas[Z.puesto].firstChild && EN_TELEFONO();
  if (puestoArriba) zonas[Z.cab].append(zonas[Z.puesto]);
  for (const grupo of conConteo ? PANELES_DEL_INDICE : PANELES_JUNTOS) {
    const suyas = grupo.filter((z) => !(puestoArriba && z === "puesto")).map((z) => zonas[Z[z]]);
    const panel = nodo("div", `cg-panel cg-panel-${grupo[0]}`, suyas);
    panel.classList.toggle("cg-panel-vacio", !suyas.some((z) => z.firstChild));
    carril.append(panel);
  }
  sincronizarCarril(carril);
  agruparRadar(carril);
  escucharAyudaDelIndice();
  /* «¿Cómo se lee?» mide lo que se ve del carril (`--ancho-carril`). En el
   * teléfono va siempre abierta: se mide el alto de la fila sin ella
   * (`--alto-ayuda`), se abre y se reparte en columnas. En escritorio sigue
   * siendo un desplegable. */
  const medir = () => {
    if (!carril.isConnected) return;
    carril.style.setProperty("--ancho-carril", `${carril.clientWidth}px`);
    const d = carril.querySelector(".cg-zona-ayuda details");
    if (d && EN_TELEFONO()) {
      carril.classList.add("cg-medir-ayuda");
      carril.style.setProperty("--alto-ayuda", `${carril.offsetHeight}px`);
      carril.classList.remove("cg-medir-ayuda");
      if (!d.open) d.open = true; else ajustarAyuda(d);
    } else if (d && d.open) ajustarAyuda(d);
  };
  if (typeof ResizeObserver === "function") new ResizeObserver(medir).observe(carril);
  /* El aviso «desliza ›» se mide contra la tarjeta: va cuando ya está en el documento. */
  if (typeof requestAnimationFrame === "function") requestAnimationFrame(() => {
    if (carril.isConnected && window.Rubros && window.Rubros.pistaDesliza) window.Rubros.pistaDesliza(carril);
  });
  return carril;
}
/* «Por plataforma» en el teléfono: el radar con su leyenda y la tabla con sus
 * notas van cada uno en su bloque, así los dos lados se centran entre sí. En
 * escritorio no se toca. */
function agruparRadar(carril) {
  if (!EN_TELEFONO()) return;
  for (const caja of carril.querySelectorAll(".radar .arana-caja")) {
    const svg = caja.querySelector(":scope > svg.arana");
    const pie = caja.querySelector(":scope > .arana-pie");
    if (!svg || !pie || caja.querySelector(":scope > .arana-graf")) continue;
    const graf = nodo("div", "arana-graf");
    const datos = nodo("div", "arana-datos");
    const ley = pie.querySelector(":scope > .arana-leyenda");
    const escala = caja.querySelector(":scope > .escala-ajustada");
    caja.insertBefore(graf, svg);
    graf.append(svg);
    if (ley) graf.append(ley);
    datos.append(...pie.children);
    if (escala) datos.append(escala);
    pie.replaceWith(datos);
  }
}
/* Al comparar marcas, las filas del índice se mueven juntas; manda la que toca
 * la persona. Sin comparación cada fila se desliza por su cuenta. */
function sincronizarCarril(carril) {
  const indice = () => carril.closest(".indice");
  const tomar = () => { const i = indice(); if (i) i._cgGuia = carril; };
  carril.addEventListener("touchstart", tomar, { passive: true });
  carril.addEventListener("pointerdown", tomar);
  carril.addEventListener("wheel", tomar, { passive: true });
  carril.addEventListener("focusin", tomar);
  carril.addEventListener("scroll", () => {
    const i = indice();
    if (!i || !i.closest(".ficha.comparando, .ficha.con-cartera")) return;
    if (i._cgGuia && i._cgGuia !== carril) return;
    /* Las filas que siguen a la guía no se ajustan solas a su columna mientras
     * se mueven (`cg-sigue-guia`, sin scroll-snap): si no, cada scroll copiado
     * peleaba con su propio ajuste. Al parar, vuelven a ajustarse. */
    for (const otro of i.querySelectorAll(":scope > .card > .cg-carril")) {
      if (otro === carril) continue;
      otro.classList.add("cg-sigue-guia");
      if (otro.scrollLeft !== carril.scrollLeft) otro.scrollLeft = carril.scrollLeft;
    }
    clearTimeout(i._cgSoltar);
    i._cgSoltar = setTimeout(() => {
      i.querySelectorAll(":scope > .card > .cg-sigue-guia").forEach((c) => c.classList.remove("cg-sigue-guia"));
    }, AYUDA_EN_COLUMNAS.soltarGuiaMs);
  }, { passive: true });
}
/* «¿Cómo se lee?» en el índice: en el teléfono el título no la cierra (va
 * siempre abierta); en escritorio, antes de abrir se guarda el alto de cada
 * carril (`--alto-ayuda`). Se escucha una vez para todo el documento. */
let AYUDA_DEL_INDICE = false;
function escucharAyudaDelIndice() {
  if (AYUDA_DEL_INDICE || typeof document.addEventListener !== "function") return;
  AYUDA_DEL_INDICE = true;
  document.addEventListener("click", (e) => {
    const s = e.target.closest && e.target.closest(".cg-zona-ayuda summary");
    if (!s) return;
    if (EN_TELEFONO()) { e.preventDefault(); return; }
    if (s.parentElement.open) return;
    const indice = s.closest(".ficha .indice");
    if (!indice) return;
    for (const c of indice.querySelectorAll(":scope > .card > .cg-carril")) c.style.setProperty("--alto-ayuda", `${c.offsetHeight}px`);
  }, true);
  document.addEventListener("toggle", (e) => {
    if (e.target && e.target.matches && e.target.matches(".cg-zona-ayuda details")) ajustarAyuda(e.target);
  }, true);
}
/* «¿Cómo se lee?» abierta en el teléfono se reparte en columnas sin alargar la
 * fila: lo anterior a la tabla, la tabla entera y lo posterior van cada uno en
 * su columna (sin tabla, dos columnas balanceadas). Al cerrar se quitan los
 * estilos en línea. Medidas en px. */
const AYUDA_EN_COLUMNAS = {
  minima: 240, sinCarril: 372, margen: 32, hueco: 24, altoBase: 340, extras: [0, 40, 80], masColumnas: 5,
  /* Lo que la tabla necesita además de su alto: título arriba, «Sigue» abajo y aire. */
  sobreLaTabla: 44 + 52 + 16, sigueAlBorde: 16, vistoAntesDelBorde: 80, soltarGuiaMs: 300,
};
function ajustarAyuda(d) {
  const panel = d.closest(".cg-panel");
  if (!panel || !EN_TELEFONO()) return;
  const A = AYUDA_EN_COLUMNAS;
  d.querySelectorAll(":scope > .cg-sigue, :scope > .cg-ancla-ayuda").forEach((b) => b.remove());
  if (!d.open) { panel.style.width = ""; d.style.columns = ""; d.style.width = ""; d.style.maxHeight = ""; d.classList.remove("cg-junta"); return; }
  d.style.maxHeight = "";
  const hijos = [...d.children], t = hijos.findIndex((n) => n.tagName === "TABLE");
  let n = t < 0 ? 2 : (t > 0 ? 1 : 0) + 1 + (t < hijos.length - 1 ? 1 : 0);
  const carril = d.closest(".cg-carril");
  /* Cada columna mide lo que se ve del carril; las siguientes quedan a la derecha. */
  const col = Math.max(A.minima, (carril ? carril.clientWidth : A.sinCarril) - A.margen);
  let ancho = 0;
  const columnas = (k) => { ancho = k * col + (k - 1) * A.hueco; d.style.columns = String(k); d.style.width = `${ancho}px`; };
  /* Nada de texto huérfano en una columna aparte: se prueba, en orden, (1) una
   * columna menos con la tabla sin cortar la columna (`cg-junta`: el texto de
   * después va debajo de la tabla) y (2) las columnas previstas, cada una con
   * hasta 80 px más de alto; gana la primera en la que todo cabe. */
  const base = parseFloat(getComputedStyle(d).maxHeight) || A.altoBase;
  const probar = (k, junta, extra) => {
    d.classList.toggle("cg-junta", junta);
    columnas(k);
    /* La tabla no se parte: el alto nunca baja de lo que ella necesita. */
    const tabla = d.querySelector(":scope > table");
    const necesario = tabla ? Math.ceil(tabla.getBoundingClientRect().height) + A.sobreLaTabla : 0;
    d.style.maxHeight = `${Math.max(base + extra, necesario)}px`;
    return d.scrollWidth <= ancho + 2;
  };
  const tras = t >= 0 && t < hijos.length - 1;
  let listo = false;
  if (tras && n > 1) {
    for (const extra of A.extras) if (probar(n - 1, true, extra)) { n -= 1; listo = true; break; }
  }
  if (!listo) {
    for (const extra of A.extras) if (probar(n, false, extra)) { listo = true; break; }
    /* Textos largos: una o más columnas, equilibradas, en vez de una de desborde casi vacía. */
    for (let k = n + 1; !listo && k <= n + A.masColumnas; k++) {
      for (const extra of A.extras.slice(0, 2)) if (probar(k, false, extra)) { n = k; listo = true; break; }
    }
    if (!listo) probar(n, false, 0);
  }
  panel.style.width = `${Math.max(ancho, Math.ceil(d.scrollWidth)) + A.margen}px`;
  /* Paradas del deslizamiento: una marca invisible al inicio de cada columna, así
   * al deslizar con el dedo la fila queda justo en una columna, no a medias. */
  for (let k = 0; k < n; k++) {
    const a = nodo("span", "cg-ancla-ayuda");
    a.setAttribute("aria-hidden", "true");
    a.style.left = `${k * (col + A.hueco)}px`;
    a.style.width = `${col}px`;
    d.append(a);
  }
  /* Al pie de cada columna (menos la última), «Sigue» avisa que el texto continúa
   * a la derecha y lleva ahí. */
  for (let k = 1; k < n; k++) {
    const b = nodo("button", "cg-sigue", "Sigue");
    b.type = "button";
    b.style.left = `${k * col + (k - 1) * A.hueco}px`;
    b.setAttribute("aria-label", "Seguir leyendo a la derecha");
    b.addEventListener("click", (e) => {
      e.preventDefault();
      if (!carril) return;
      const x = d.getBoundingClientRect().left + k * (col + A.hueco) - carril.getBoundingClientRect().left;
      carril.scrollTo({ left: carril.scrollLeft + x - A.sigueAlBorde, behavior: SIN_MOVIMIENTO() ? "auto" : "smooth" });
    });
    d.append(b);
  }
  if (carril && !carril._cgSigue) {
    carril._cgSigue = true;
    /* El aviso se apaga cuando la columna siguiente ya está a la vista. */
    const revisar = () => {
      const borde = carril.getBoundingClientRect().right - A.vistoAntesDelBorde;
      carril.querySelectorAll(".cg-sigue").forEach((b) => b.classList.toggle("cg-visto", b.getBoundingClientRect().right + A.hueco < borde));
    };
    carril.addEventListener("scroll", revisar, { passive: true });
  }
}

/** La serie de la marca comparada en una dimensión: `{nombre, valor,
 *  superficies}`, o `null` sin comparación o si la marca no tiene esa
 *  dimensión. */
function serieComparada(cmp, clave) {
  const x = cmp && cmp.vs ? cmp.vs.f[clave] : null;
  if (!x) return null;
  /* Sin menciones no es un cero medido: la comparada va sin cifra, ni total ni por plataforma. */
  const sinM = clave !== "vis" && sinMencionesEn(x);
  return { nombre: cmp.vs.nombre, valor: x.sin_dato || sinM ? null : x.puntaje, sinMenciones: sinM,
    superficies: sinM ? (x.superficies || []).map((s) => ({ ...s, puntaje: null, sin_menciones: true })) : x.superficies || [] };
}
/** Ninguna respuesta nombró a la marca en esta dimensión (lo dice su puesto). */
const sinMencionesEn = (x) => !!(x && x.posicion && x.posicion.sin_menciones);
/** Lo que va en lugar de la cifra cuando la marca no tiene una. */
const TEXTO_SIN_MENCIONES = "Sin menciones";

function tarjetaDeVisibilidad(f, d, bid, cmp) {
  const x = f.vis;
  const texto = x.sin_dato ? "—" : fmt(x.puntaje);
  const otra = serieComparada(cmp, "vis");
  return tarjetaDeIndice("Visibilidad",
    "Cuánto y qué tan arriba la nombran las IA cuando alguien pregunta por su rubro.", [
      otra ? null : nodo("p", "small muted cg-instruccion", leyendaEscala(false)),
      relojDeFicha(x.sin_dato ? null : x.puntaje, false, "Visibilidad", texto, x.promedio, otra, "vis", d.nombre),
      leyendaDeSeries(d.nombre, x.sin_dato ? null : x.puntaje, otra, false),
      otra ? fraseDeComparacion(d.nombre, x.sin_dato ? null : x.puntaje, x.posicion, otra, cmp.vs.f.vis ? cmp.vs.f.vis.posicion : null, "vis", "Visibilidad") : null,
      d.corpus && d.corpus.texto ? nodo("p", "small muted", d.corpus.texto) : null,
      puestoDeFicha(x.posicion),
      franjaDeFicha(x.ranking, bid, false, cmp, "vis"),
      aranaDeFicha(x, d.nombre, d, otra),
      ayudaDeVisibilidad(),
    ]);
}

/** Con signo: Confiabilidad y la tercera dimensión del índice. */
function tarjetaConSigno(titulo, definicion, x, bid, etiqueta, ayudaPropia, cmp, clave, nombreMarca) {
  /* Sin menciones el medidor no muestra cifra ni la frase del cero («Ni a favor ni en contra»): no hubo
   * nada que medir. La aguja del promedio queda, rotulada «Promedio», como referencia del rubro. */
  const sinM = sinMencionesEn(x);
  const valor = x.sin_dato || sinM ? null : x.puntaje;
  const texto = sinM ? TEXTO_SIN_MENCIONES : x.sin_dato ? "—" : conSigno(x.puntaje);
  const sups = sinM ? x.superficies.map((s) => ({ ...s, puntaje: null, sin_menciones: true })) : x.superficies;
  /* Con comparación, la marca comparada sin esta dimensión no tiene serie:
   * se dice en la leyenda en vez de dibujar un cero que no existe. */
  const otra = cmp && cmp.vs ? (serieComparada(cmp, clave) || { nombre: cmp.vs.nombre, valor: null, superficies: [] }) : null;
  return tarjetaDeIndice(titulo, definicion, [
    otra ? null : nodo("p", "small muted cg-instruccion", leyendaEscala(true)),
    relojDeFicha(valor, true, titulo, texto, x.promedio, otra, clave, nombreMarca),
    leyendaDeSeries(nombreMarca, valor, otra, true),
    otra ? fraseDeComparacion(nombreMarca, valor, x.posicion, otra, cmp.vs.f[clave] ? cmp.vs.f[clave].posicion : null, clave, titulo) : null,
    x.frase && !sinM ? nodo("p", "frase", x.frase) : null,
    puestoDeFicha(x.posicion),
    conteoDeMenciones(x.conteo),
    franjaDeFicha(x.ranking, bid, true, cmp, clave),
    sups.length ? barrasPorPlataforma(sups, x.promedio, otra, clave, nombreMarca, valor) : null,
    clave === "conf" ? ayudaDeConfiabilidad() : clave === "rec" ? ayudaDeRecomendacion()
      : (x.ayuda || ayudaPropia ? ayudaDe(x.ayuda || ayudaPropia) : null),
  ], etiqueta);
}
/** El conteo de menciones con veredicto de los jueces. Se rotula como lo que
 *  es: no es la base del puntaje, y las pendientes solo salen si las hay. */
function conteoDeMenciones(c) {
  if (!c) return null;
  const par = (clase, n, texto) => nodo("span", null, nodo("i", `k ${clase}`), `${entero(n)} ${texto}`);
  return soloDeLaMarca(nodo("div", "conteo",
    nodo("div", "mini-tit", "Menciones juzgadas"),
    nodo("div", "cuenta", par("pos", c.a_favor, "a favor"), par("zero", c.neutras, c.neutras === 1 ? "neutra" : "neutras"),
      c.mixtas == null ? null : par("mix", c.mixtas, c.mixtas === 1 ? "mixta" : "mixtas"), par("neg", c.en_contra, "en contra")),
    c.pendientes > 0 ? nodo("p", "small muted", `${contar(c.pendientes, "mención", "menciones")} sin acuerdo entre los jueces.`) : null,
    nodo("p", "small muted", "Cuenta las menciones con veredicto de los jueces; puede no coincidir exactamente con lo que suma el puntaje.")));
}
const DEFINICION_CONFIABILIDAD = "En qué tono la nombran las IA cuando alguien pregunta en quién confiar dentro de su rubro.";
const DEFINICION_RECOMENDACION = "Si las IA la recomiendan o la desaconsejan cuando alguien pide opciones en su rubro.";
const AYUDA_RECOMENDACION =
  `Va de ${MENOS}100 a 100. Cuenta las veces que las IA la recomiendan o la desaconsejan, y en qué orden lo hacen.`;

/** La tercera dimensión todavía no se publica: la tarjeta existe y
 *  lo dice, sin una sola cifra inventada. */
function tarjetaEnPreparacion(titulo, definicion) {
  return soloDeLaMarca(tarjetaDeIndice(titulo, definicion, [
    nodo("div", "en-preparacion", nodo("b", null, "En preparación"),
      nodo("span", null, "Todavía no se publica esta medición. Cuando esté lista aparecerá aquí, con su puesto y su detalle por plataforma.")),
  ], nodo("span", "badge prelim", "En preparación")));
}

/** El detalle por plataforma y el camino a las respuestas completas: lo que
 *  permite auditar un cero medido. */
function detalleDeRespuestas(d) {
  if (!d.superficies || !d.superficies.length) return null;
  const det = soloDeLaMarca(nodo("details", "mas"));
  det.append(nodo("summary", null, CON_RESPUESTAS ? "Ver el detalle por plataforma y sus respuestas" : "Ver el detalle por plataforma"));
  if (d.corpus && d.corpus.por_superficie) det.append(nodo("p", "small muted", d.corpus.por_superficie));
  d.superficies.forEach((s) => det.append(bloqueSuperficie(s, d)));
  return det;
}

/* ── La cabecera ── */
function cabeceraDeMarca(d, bid, E) {
  const cats = d.categorias_de_la_marca || [];
  const chips = nodo("div", "chips");
  if (cats.length) {
    cats.forEach((c) => {
      const b = boton(`f-chip${c.actual ? " on" : ""}`, c.nombre, c.actual ? null : () => verMarca(bid, c.id));
      b.disabled = !!c.actual;
      b.setAttribute("aria-pressed", String(!!c.actual));
      chips.append(b);
    });
  } else {
    chips.append(nodo("span", "f-chip", d.categoria.nombre));
  }
  const j = d.jerarquia;
  if (j && j.madre && j.madre.brand_id) {
    chips.append(boton("f-chip", [`Grupo ${j.madre.nombre} `, nodo("span", "flecha", "→")], () => verMarca(j.madre.brand_id)));
  }
  return nodo("div", "cab", logoDeFicha(d.logo, d.nombre, "lg"),
    nodo("div", "cab-texto", nodo("h2", "cg-marca-titulo", nodo("span", "cg-des-rubro", NOMBRE_DEL_PANEL()), nodo("span", "cg-des-punto", "•"), d.nombre), chips));
}

/* ── Comparar con otra marca y la cartera ────────────────────────────────
 *
 * La comparación es estado de la dirección (`?vs=` y `&cartera=`): se puede
 * compartir y recargar. `FICHA` es la ficha en pantalla con lo que se pidió
 * para compararla; `cargarComparacion` valida lo pedido contra el servidor
 * (una marca de otra categoría o que no existe se ignora y sale de la
 * dirección) y `pintarFichaComparada` repinta solo lo que cambia: la
 * cabecera, la cartera, el índice y las fuentes. La zona cualitativa es
 * siempre la de la marca de la ficha: de la comparada no se pide nunca. */

/** Cuántas marcas, además de la de la ficha, admite una cartera. El mismo
 *  valor que `cartera.TOPE_DE_CARTERA` del servidor (un test los compara). */
const TOPE_DE_CARTERA = 10;

/** La ficha en pantalla y su comparación. */
let FICHA = null;
/** Cada `verMarca` toma un número: lo que llega tarde de otra ficha se descarta. */
let FICHA_EN_PANTALLA = 0;

/* Lo pedido para la ficha en pantalla, una vez por dirección: cambiar de
 * marca comparada y volver no repite la consulta. Un error no se guarda. */
const PEDIDOS = new Map();
function pedirUnaVez(url) {
  if (!PEDIDOS.has(url)) {
    const p = pedir(url);
    PEDIDOS.set(url, p);
    p.catch(() => PEDIDOS.delete(url));
  }
  return PEDIDOS.get(url);
}
const q_ = encodeURIComponent;
const urlDeCartera = (E, extras, sufijo = "") =>
  `/api/marca/${q_(E.bid)}/cartera${sufijo}?categoria=${q_(E.d.category_id)}&marcas=${[E.vs.id, ...extras].map(q_).join(",")}`;

/** Valida lo pedido y deja en `E` la marca comparada (`E.vs`) y la cartera
 *  (`E.cartera`), o `null`. Publica la dirección de lo que se va a mostrar:
 *  lo que no se pudo usar sale de ella sin crear una entrada de historial. */
async function cargarComparacion(E, pedido) {
  const cid = E.d.category_id;
  let vs = pedido.vs && pedido.vs !== E.bid ? pedido.vs : null;
  let dv = null;
  if (vs) {
    try { dv = await pedirUnaVez(`/api/marca/${q_(vs)}?categoria=${q_(cid)}`); } catch { dv = null; }
    /* Solo una marca de la MISMA categoría: el servidor da 404 si no está en
     * ella, y una ficha de grupo no tiene índice que comparar. */
    if (!dv || dv.solo_grupo || dv.category_id !== cid) { dv = null; vs = null; }
  }
  E.vs = dv ? { id: vs, nombre: dv.nombre, logo: dv.logo, d: dv, f: datosDeFicha(dv) } : null;
  E.cartera = null;
  E.errorCartera = null;
  let extras = vs ? (pedido.cartera || []).filter((b) => b !== vs && b !== E.bid) : [];
  if (extras.length) {
    try {
      const c = await pedirUnaVez(urlDeCartera(E, extras));
      const dentro = new Set(c.marcas.map((m) => m.brand_id));
      extras = extras.filter((b) => dentro.has(b));
      if (extras.length) E.cartera = { d: c, extras, fuentes: urlDeCartera(E, extras, "/fuentes") };
    } catch (err) {
      /* Sin el promedio de la selección la ficha sigue: compara con la
       * primera marca contra el promedio del rubro, y lo avisa. */
      console.error("[ficha] promedio de tu selección:", err);
      extras = [];
      E.errorCartera = true;
    }
  }
  if (!E.cartera) extras = [];
  ruta = { ...ruta, vs, cartera: extras };
  const h = rutaAHash(ruta);
  if (h !== location.hash) history.replaceState(null, "", h);
}

/** Cambia lo que se compara sin recargar la ficha. Atrás vuelve a lo anterior. */
async function cambiarComparacion(E, pedido) {
  if (E !== FICHA) return;
  publicar({ ...ruta, vs: pedido.vs || null, cartera: pedido.vs ? (pedido.cartera || []) : [] });
  E.nodos.raiz.setAttribute("aria-busy", "true");
  /* Si la carga falla, la ficha no queda marcada «ocupada» (la precarga la taparía para siempre). */
  try { await cargarComparacion(E, pedido); } finally { E.nodos.raiz.removeAttribute("aria-busy"); }
  if (E === FICHA) pintarFichaComparada(E);
}

/** Con cartera, la referencia de los gráficos es el promedio de la cartera y
 *  no el de la categoría. */
function conReferencia(f, E) {
  if (!E.cartera) return f;
  const dims = {};
  E.cartera.d.dimensiones.forEach((x) => { dims[x.clave] = x.promedio; });
  const con = (x, clave) => (x ? { ...x, promedio: promedioDeFicha(dims[clave], ROTULO_CARTERA) } : x);
  return { vis: con(f.vis, "visibilidad"), conf: con(f.conf, "confiabilidad"), rec: con(f.rec, "recomendacion") };
}

/** Repinta las partes de la ficha que dependen de la comparación. */
function pintarFichaComparada(E) {
  const { d, bid, nodos } = E;
  CATEGORIA_DE_LA_FICHA = (d.categoria && d.categoria.nombre) || null;
  const cmp = { vs: E.vs, cartera: E.cartera ? E.cartera.extras : [] };
  const f = conReferencia(E.f, E);
  nodos.raiz.className = ["ficha", E.vs ? "comparando" : null, E.cartera ? "con-cartera" : null].filter(Boolean).join(" ");
  nodos.cab.replaceChildren(cabeceraDeMarca(d, bid, E));
  /* «Comparar» va en su ancla al inicio de la ficha: pegada arriba a la
   * derecha, baja con el scroll junto a «Volver al rubro». */
  nodos.ancla.replaceChildren(controlesDeComparacion(E));
  /* Lo que se ve, antes de reemplazarlo: cada gráfico pasa de ahí a lo nuevo. */
  const previoMov = medirMovimiento(nodos.raiz);
  E.previoDelMovimiento = previoMov;
  /* Cada bloque se pinta por su cuenta: si uno falla, los demás siguen en
   * pantalla y el que falló lo dice con palabras, sin detalles técnicos. */
  const avisoDeError = (donde, err) => {
    console.error(`[ficha] ${donde}:`, err);
    return nodo("p", "nota aviso cg-error-dibujo", `No se pudo mostrar ${donde}. Recarga la página para intentarlo de nuevo.`);
  };
  try {
    const previo = medirCartera(nodos.cartera);
    nodos.cartera.replaceChildren(...(E.cartera ? [seccionDeCartera(E)] : []));
    animarCartera(nodos.cartera, previo);
  } catch (err) { nodos.cartera.replaceChildren(avisoDeError("la sección de tu selección", err)); }
  const nombreRec = (d.nombres_de_dimension || {}).recomendacion || "Recomendación";
  try {
    nodos.indice.replaceChildren(seccion("Cómo aparece frente a su rubro", null,
      `Lo que responden las IA cuando alguien les pregunta por el rubro «${d.categoria.nombre}» en Chile, sin nombrar a la marca.`,
      nodo("div", "indice cg-alineado",
        tarjetaDeVisibilidad(f, d, bid, cmp),
        f.conf ? tarjetaConSigno("Confiabilidad", DEFINICION_CONFIABILIDAD, f.conf, bid, null, null, cmp, "conf", d.nombre) : null,
        f.rec ? tarjetaConSigno(nombreRec, DEFINICION_RECOMENDACION, f.rec, bid, null, AYUDA_RECOMENDACION, cmp, "rec", d.nombre)
          : tarjetaEnPreparacion(nombreRec, DEFINICION_RECOMENDACION))));
    moverDesde(nodos.indice, previoMov);
  } catch (err) { nodos.indice.replaceChildren(avisoDeError("el índice", err)); }
  /* Lo que no compara se oculta mientras se compara. La primera vez, sin
   * movimiento; al volver, lo del índice (recién armado) entra creciendo. */
  const comparando = !!(E.vs || E.cartera);
  const primera = E.comparaba === undefined;
  if (E.comparaba && !comparando && nodos.indice.querySelectorAll) {
    nodos.indice.querySelectorAll("[data-solo-marca]").forEach((n) => { n.hidden = true; });
  }
  /* Las fuentes de la marca se piden y se pintan una vez por ficha; cambiar
   * la comparación solo cambia sus series. */
  const extras = {
    vs: E.vs ? { nombre: E.vs.nombre, url: `/api/marca/${q_(E.vs.id)}/fuentes` } : null,
    cartera: E.cartera ? E.cartera.fuentes : null,
  };
  try {
    if (E.fuentes) E.fuentes.comparar(extras);
    else {
      E.fuentes = tarjetaDeFuentes(bid, d.nombre, extras, previoMov);
      nodos.fuentes.replaceChildren(E.fuentes);
    }
  } catch (err) { nodos.fuentes.replaceChildren(avisoDeError("las fuentes citadas", err)); }
  alternarSoloDeLaMarca(nodos.raiz, comparando, !primera);
  E.comparaba = comparando;
}

/** Cuántos logos de las marcas comparadas se ven en el botón; el resto va como «+N». */
const FOTOS_DE_COMPARADAS = 3;

/** Un solo botón para comparar. Sin comparación: «Comparar con otras marcas».
 *  Comparando: «Comparando N marcas · Cambiar», con hasta tres logos y «+N»,
 *  y contra qué promedio se mide (el del rubro con una marca, el de tu
 *  selección con dos o más). Los dos abren el mismo diálogo. */
function controlesDeComparacion(E) {
  const caja = nodo("div", "comparar");
  const avisoDeSeleccion = E.errorCartera
    ? nodo("p", "nota aviso cg-error-cartera", "No se pudo armar el promedio de tu selección. Intenta de nuevo en unos minutos.")
    : null;
  if (!E.vs) {
    /* En el teléfono va en dos líneas y sin «otras» (CSS): «Comparar / con marcas». */
    const b = boton("f-toggle", [nodo("span", "interruptor"),
      nodo("span", "cg-txt", nodo("span", "cg-l1", "Comparar"), " ", nodo("span", "cg-l2", "con ", nodo("span", "cg-otras", "otras "), "marcas"))],
      () => elegirComparacion(E));
    b.setAttribute("aria-pressed", "false");
    caja.append(...[b, avisoDeSeleccion].filter(Boolean));
    return caja;
  }
  const extras = E.cartera ? E.cartera.extras.length : 0;
  const total = 1 + extras;
  /* El interruptor deja de comparar; el resto del botón abre la elección de marcas. */
  const interruptor = nodo("span", "interruptor");
  interruptor.title = "Dejar de comparar";
  const b = boton("f-toggle on", [interruptor,
    nodo("span", null, `Comparando ${contar(total, "marca", "marcas")}`), nodo("span", "cg-cambiar", "Cambiar")],
    (e) => (e && e.target && e.target.closest && e.target.closest(".interruptor") ? cambiarComparacion(E, { vs: null }) : elegirComparacion(E)));
  b.setAttribute("aria-pressed", "true");
  b.title = "Cambiar las marcas comparadas";
  const porId = {};
  if (E.cartera) E.cartera.d.marcas.forEach((m) => { porId[m.brand_id] = m; });
  const comparadas = [E.vs, ...(E.cartera ? E.cartera.extras.map((id) => porId[id]).filter(Boolean) : [])];
  const resto = comparadas.length - FOTOS_DE_COMPARADAS;
  caja.append(nodo("div", "cg-par", b,
    nodo("div", "comparando",
      nodo("span", "cg-fotos", comparadas.slice(0, FOTOS_DE_COMPARADAS).map((m) => {
        /* Solo el logo (o sus iniciales): el nombre va en la ayuda. */
        const f = logoDeFicha(m.logo, m.nombre, "sm");
        f.title = m.nombre;
        return f;
      })),
      resto > 0 ? nodo("span", "cg-mas", `+${resto}`) : null,
      nodo("span", "cg-ref", extras ? "promedio de tu selección" : "promedio del rubro"))));
  if (avisoDeSeleccion) caja.append(avisoDeSeleccion);
  return caja;
}

/** El diálogo único: una o más marcas del rubro. La primera elegida es la que
 *  se dibuja junto a la marca; con dos o más, el promedio de referencia pasa
 *  a ser el de la selección. Sin ninguna, se quita la comparación. */
async function elegirComparacion(E) {
  const previas = E.vs ? [E.vs.id, ...(E.cartera ? E.cartera.extras : [])] : [];
  const r = await abrirEleccion({
    titulo: "Elige una o más marcas",
    bajada: `La primera que marques se dibuja junto a ${E.d.nombre} en cada gráfico, del mismo color y más clara. ` +
      "Con dos o más, el promedio de referencia deja de ser el de todo el rubro y pasa a ser el de tu selección.",
    cid: E.d.category_id, multiple: true, comparar: true, excluir: [], fijas: [E.bid], elegidas: previas,
  });
  if (!r) return;
  if (!r.length) return cambiarComparacion(E, { vs: null });
  cambiarComparacion(E, { vs: r[0], cartera: r.slice(1) });
}

/* ── El selector de marcas (modal) ── */
let ELECCION = null;
const MARCAS_PARA_ELEGIR = new Map();
function marcasDeLaCategoria(cid) {
  if (!MARCAS_PARA_ELEGIR.has(cid)) {
    const p = pedir(`/api/categoria/${q_(cid)}`).then((c) => (c.bandas || []).flatMap((b) => b.marcas || []));
    p.catch(() => MARCAS_PARA_ELEGIR.delete(cid));
    MARCAS_PARA_ELEGIR.set(cid, p);
  }
  return MARCAS_PARA_ELEGIR.get(cid);
}
const sinTildes = (t) => String(t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

/** Abre el selector y resuelve con la lista elegida, o `null` si se cierra
 *  sin elegir. `multiple`: casillas y un botón para aplicar; si no, elegir
 *  una marca cierra el selector. `fijas` van marcadas y no se pueden quitar. */
function abrirEleccion(o) {
  const dlg = document.getElementById("elegir-marca");
  if (!dlg) return Promise.resolve(null);
  if (ELECCION) cerrarEleccion(null);
  return new Promise((resolver) => {
    ELECCION = { ...o, resolver, elegidas: new Set(o.elegidas || []), origen: document.activeElement };
    document.getElementById("elegir-tit").textContent = o.titulo;
    /* La marca base va arriba del título, no como opción: nunca sale de la selección. */
    let base = document.getElementById("elegir-base");
    if (!base) {
      base = nodo("div", "elegir-base");
      base.id = "elegir-base";
      dlg.insertBefore(base, dlg.firstChild);
    }
    base.replaceChildren();
    base.hidden = true;
    const buscar = nodo("input", "buscar-marca");
    buscar.type = "search";
    buscar.placeholder = "Buscar marca";
    buscar.setAttribute("aria-label", "Buscar marca");
    document.getElementById("elegir-meta").replaceChildren(nodo("p", null, o.bajada), buscar);
    document.getElementById("elegir-cuerpo").replaceChildren(nodo("p", "nota tenue", "Cargando…"));
    document.getElementById("elegir-pie").replaceChildren();
    if (!dlg.open) dlg.showModal();
    marcasDeLaCategoria(o.cid).then((marcas) => {
      if (!ELECCION || ELECCION.resolver !== resolver) return;
      pintarEleccion(marcas, buscar);
    }).catch(() => {
      document.getElementById("elegir-cuerpo").replaceChildren(nodo("p", "nota aviso", "No se pudieron cargar las marcas. Intenta de nuevo en unos minutos."));
    });
  });
}

function cerrarEleccion(valor) {
  const e = ELECCION;
  ELECCION = null;
  const dlg = document.getElementById("elegir-marca");
  if (dlg && dlg.open) dlg.close();
  if (e) {
    e.resolver(valor);
    if (e.origen && document.contains(e.origen)) e.origen.focus();
  }
}

function pintarEleccion(marcas, buscar) {
  const e = ELECCION;
  const fuera = new Set(e.excluir || []);
  const fijas = new Set(e.fijas || []);
  const lista = marcas.filter((m) => !fuera.has(m.brand_id) && !fijas.has(m.brand_id));
  const base = document.getElementById("elegir-base");
  const propia = marcas.find((m) => m.brand_id === (e.fijas || [])[0]);
  if (base && propia) {
    base.replaceChildren(logoDeFicha(propia.logo, propia.nombre, "sm"), nodo("span", "nom", propia.nombre));
    base.hidden = false;
  }
  const cuerpo = document.getElementById("elegir-cuerpo");
  const pie = document.getElementById("elegir-pie");
  const cuantas = nodo("span", "muted");
  const aplicar = boton("aplicar", "Aplicar", () => cerrarEleccion([...e.elegidas]));
  /* Sin comparación previa y sin marcas elegidas no hay nada que aplicar. */
  const habiaComparacion = e.elegidas.size > 0;
  /* «Borrar comparación» desmarca todo; se aplica con el botón principal. */
  const quitar = boton("quitar", "Borrar comparación", () => {
    e.elegidas.clear();
    opciones.forEach((op) => { if (op.caja) op.caja.checked = false; });
    actualizar();
  });
  const opciones = lista.map((m) => {
    const contenido = [logoDeFicha(m.logo, m.nombre, "sm"), nodo("span", "nom", m.nombre),
      fijas.has(m.brand_id) ? nodo("span", "muted small", "comparada") : null];
    let op;
    if (e.multiple) {
      const caja = nodo("input");
      caja.type = "checkbox";
      caja.checked = fijas.has(m.brand_id) || e.elegidas.has(m.brand_id);
      caja.disabled = fijas.has(m.brand_id);
      caja.onchange = () => {
        if (caja.checked) e.elegidas.add(m.brand_id); else e.elegidas.delete(m.brand_id);
        actualizar();
      };
      op = nodo("label", "op-marca", caja, contenido);
      op.caja = caja;
    } else {
      op = boton(`op-marca${m.brand_id === e.marcada ? " on" : ""}`, contenido, () => cerrarEleccion([m.brand_id]));
      if (m.brand_id === e.marcada) op.setAttribute("aria-current", "true");
    }
    op.dataset.nombre = sinTildes(m.nombre);
    op.dataset.marca = m.brand_id;
    return op;
  });
  /* El tope cuenta las marcas además de la de la ficha: la comparada y las
   * elegidas. Llegado al tope, las que faltan se apagan. */
  const actualizar = () => {
    if (!e.multiple) return;
    const usadas = e.elegidas.size + Math.max(0, fijas.size - 1);
    opciones.forEach((op) => { if (!fijas.has(op.dataset.marca)) op.caja.disabled = !op.caja.checked && usadas >= TOPE_DE_CARTERA; });
    if (e.comparar) {
      const n = e.elegidas.size;
      cuantas.textContent = n === 0 ? `Elige al menos una · hasta ${TOPE_DE_CARTERA}`
        : n === 1 ? "1 marca · promedio: todo el rubro"
        : `${n} marcas · promedio: tu selección`;
      aplicar.textContent = n === 0 ? "Aplicar" : "Comparar";
      aplicar.hidden = n === 0 && !habiaComparacion;
      quitar.disabled = n === 0;
    } else
    cuantas.textContent = `${contar(usadas + 1, "marca", "marcas")} en tu selección · hasta ${TOPE_DE_CARTERA + 1}`;
  };
  buscar.oninput = () => {
    const t = sinTildes(buscar.value.trim());
    opciones.forEach((op) => { op.hidden = !!t && !op.dataset.nombre.includes(t); });
  };
  cuerpo.replaceChildren(nodo("div", "opciones", opciones));
  if (e.multiple) {
    pie.replaceChildren(cuantas, nodo("div", "pie-botones", e.comparar ? quitar : boton("enlace", "Cancelar", () => cerrarEleccion(null)), aplicar));
    actualizar();
  }
}

/* ── La cartera: la marca contra su competencia directa ──────────────────
 *
 * Cuatro paneles —las tres dimensiones del índice y las fuentes citadas—
 * con una fila por marca de la cartera y el promedio de solo esas marcas.
 * Pasar el puntero (o el dedo) por una marca la resalta en los cuatro. Al
 * cambiar la cartera, las barras y las filas se mueven a su lugar nuevo. */
function rolEnCartera(E, id) {
  if (id === E.bid) return "propia";
  if (E.vs && id === E.vs.id) return "comparada";
  return "otra";
}

/** Una fila de barra de la cartera. `escala`: `con_signo` (cero al medio) o
 *  `cero_a_cien`. Punto único de pintura de las barras de la cartera. */
function pintarBarraDeCartera(pista, v, conSigno_, clave, rol = "otra") {
  if (v === null || v === undefined) return;
  const i = nodo("i", "c-barra");
  /* La propia, del color de su signo; las demás (la comparada incluida), el
   * mismo al 50 % con color-mix: `animarCartera` borra la opacidad. */
  i.style.background = rol === "propia" ? colorDelArco(v, conSigno_) : colorAlMedio(colorDelArco(v, conSigno_));
  const izq = conSigno_ ? (v < 0 ? MITAD - acotar(Math.abs(v), 0, 100) / 2 : MITAD) : 0;
  const ancho = conSigno_ ? acotar(Math.abs(v), 0, 100) / 2 : acotar(v, 0, 100);
  i.style.left = `${izq}%`;
  i.style.width = `${ancho}%`;
  i.dataset.clave = clave;
  i.dataset.cero = String(conSigno_ ? MITAD : 0);
  pista.append(i);
}

function filaDeCartera(E, m, contenido, clave, valorTxt, ayuda) {
  const f = nodo("div", `c-fila rol-${rolEnCartera(E, m.brand_id)}`,
    logoDeFicha(m.logo, m.nombre, "sm"), nodo("span", "nom", m.nombre), contenido, nodo("span", "v", valorTxt));
  f.dataset.marca = m.brand_id;
  f.dataset.clave = clave;
  f.tabIndex = 0;
  return conAyuda(f, ayuda);
}

/** Dónde quedó la raya del promedio de cada panel de la cartera (% del
 *  ancho), para que al repintar se mueva desde ahí. */
const POSICION_PROMEDIO_CARTERA = new Map();
function panelDeDimension(E, dim, porId) {
  const signo = dim.escala === "con_signo";
  const filas = dim.marcas.map((x) => ({ m: porId[x.brand_id], v: x.puntaje }))
    .filter((x) => x.m)
    .sort((a, b) => (b.v === null ? -Infinity : b.v) - (a.v === null ? -Infinity : a.v) || a.m.nombre.localeCompare(b.m.nombre));
  const prom = hayPromedio(dim.promedio) ? dim.promedio.puntaje : null;
  const posProm = prom === null ? null : (signo ? MITAD + acotar(prom, -100, 100) / 2 : acotar(prom, 0, 100));
  const cuerpo = nodo("div", "c-filas", filas.map((x) => {
    const pista = nodo("div", signo ? "pista signo-p" : "pista");
    const rol = rolEnCartera(E, x.m.brand_id);
    pintarBarraDeCartera(pista, x.v, signo, `${dim.clave}|${x.m.brand_id}`, rol);
    const fila = filaDeCartera(E, x.m, x.v === null ? nodo("span", "sin", "Sin dato") : pista, `${dim.clave}|fila|${x.m.brand_id}`,
      cifraDe(x.v, signo), `${x.m.nombre}: ${cifraDe(x.v, signo)}` + (prom === null ? "" : ` · ${textoPromedio(prom, signo, ROTULO_CARTERA)}`));
    /* El nombre de la marca de la ficha y el de la comparada, en el color de su barra. */
    if ((rol === "propia" || rol === "comparada") && x.v !== null && x.v !== undefined) {
      const nom = fila.querySelector(".nom");
      if (nom) nom.style.color = colorDelArco(x.v, signo);
    }
    return fila;
  }));
  /* El promedio de la cartera: UNA raya vertical que cruza todas las barras,
   * rotulada arriba («Promedio Cartera» y su cifra). Su posición se mide
   * sobre las pistas (cambia con el ancho) y se mueve desde la anterior. */
  if (prom !== null) {
    const linea = conAyuda(nodo("div", "c-prom-linea",
      nodo("span", "c-prom-rot", nodo("span", null, "Promedio de tu selección"),
        nodo("span", "c-prom-v", nodo("b", null, cifraDe(prom, signo)), nodo("span", "unidad", " pts")))),
      `${textoPromedio(prom, signo, ROTULO_CARTERA)} · ${contar(dim.promedio.marcas, "marca", "marcas")}`);
    linea.dataset.prom = String(posProm);
    cuerpo.classList.add("con-prom");
    cuerpo.append(linea);
    const previa = POSICION_PROMEDIO_CARTERA.get(dim.clave);
    const ubicar = () => {
      const ref = cuerpo.querySelector(".c-fila .pista");
      if (!ref) return;
      const c = cuerpo.getBoundingClientRect(), r = ref.getBoundingClientRect();
      if (!r.width) return;
      const pct_ = ((r.left - c.left + (r.width * posProm) / 100) / c.width) * 100;
      if (linea.dataset.ubicada !== "1" && previa !== undefined && !SIN_MOVIMIENTO()) {
        linea.style.transition = "none";
        linea.style.left = `${previa}%`;
        void linea.offsetWidth;
        linea.style.transition = "";
      }
      linea.dataset.ubicada = "1";
      linea.style.left = `${pct_}%`;
      POSICION_PROMEDIO_CARTERA.set(dim.clave, pct_);
    };
    if (typeof ResizeObserver !== "undefined") new ResizeObserver(ubicar).observe(cuerpo);
    else if (typeof requestAnimationFrame !== "undefined") requestAnimationFrame(ubicar);
  }
  return nodo("div", "c-panel",
    nodo("h3", null, dim.nombre),
    prom === null ? nodo("p", "small muted", "Sin promedio: ninguna marca de tu selección tiene esta medición.") : null,
    cuerpo,
    signo ? ejeDeBarrasDeCartera(true) : ejeDeBarrasDeCartera(false));
}
const ejeDeBarrasDeCartera = (signo) => nodo("div", "c-fila c-eje", nodo("span"), nodo("span"),
  nodo("div", "signo-ejes", signo ? [nodo("span", null, `${MENOS}100`), nodo("span", null, "0"), nodo("span", null, "+100")]
    : [nodo("span", null, "0"), nodo("span", null, "100")]), nodo("span"));

/** El panel de fuentes: el reparto de las citas por tipo de cada marca y el
 *  de la cartera. Llega aparte (una consulta por marca). */
function panelDeFuentesDeCartera(E, porId) {
  const caja = nodo("div", "c-panel c-fuentes", nodo("h3", null, "Fuentes citadas"),
    nodo("p", "nota tenue", "Cargando…"));
  const mia = FICHA_EN_PANTALLA;
  const previo = E.previoDelMovimiento || null;
  pedirUnaVez(E.cartera.fuentes).then((F) => {
    if (mia !== FICHA_EN_PANTALLA) return;
    caja.replaceChildren(...contenidoDeFuentesDeCartera(E, F, porId));
    moverDesde(caja, previo);
  }).catch(() => {
    caja.replaceChildren(nodo("h3", null, "Fuentes citadas"),
      nodo("p", "nota aviso", "No se pudieron cargar las fuentes citadas de tu selección por ahora."));
  });
  return caja;
}

/** `clave`: qué barra es, para el movimiento. */
function apiladaDePorcentajes(tipos, porcentajes, etiqueta, clave) {
  const a = nodo("div", "apilada sm", tipos.filter((t) => (porcentajes[t.id] || 0) > 0).map((t) => {
    const i = nodo("i");
    tramoQueSeMueve(i, `${clave}|${t.id}`, porcentajes[t.id], 100);
    i.style.background = colorDeTipo(t.id);
    return conAyuda(i, `${t.nombre} · ${pct(porcentajes[t.id])}`);
  }));
  a.setAttribute("role", "img");
  a.setAttribute("aria-label", `${etiqueta}: ${tipos.filter((t) => porcentajes[t.id]).map((t) => `${t.nombre} ${pct(porcentajes[t.id])}`).join(", ")}`);
  return descubrir(a, clave);
}

function contenidoDeFuentesDeCartera(E, F, porId) {
  const tipos = F.tipos || [];
  const PROPIA = "corp_propia";
  const filas = (F.marcas || []).map((x) => ({ x, m: porId[x.brand_id] })).filter((y) => y.m)
    .sort((a, b) => (b.x.porcentajes[PROPIA] || 0) - (a.x.porcentajes[PROPIA] || 0));
  const propiaTipo = tipos.find((t) => t.id === PROPIA);
  const out = [nodo("h3", null, "Fuentes citadas"),
    nodo("p", "small muted", "Cómo se reparten las citas de cada marca por tipo de fuente. A la derecha, el porcentaje de " +
      `${propiaTipo ? propiaTipo.nombre.toLowerCase() : "fuentes corporativas propias"}.`)];
  out.push(nodo("div", "c-filas", filas.map(({ x, m }) => filaDeCartera(E, m,
    x.hay_datos ? apiladaDePorcentajes(tipos, x.porcentajes, m.nombre, `cartera|fuentes|${m.brand_id}`) : nodo("span", "sin", "Sin citas"),
    `fuentes|fila|${m.brand_id}`, x.hay_datos ? pct(x.porcentajes[PROPIA] || 0) : "—", m.nombre))));
  if (F.promedio) {
    const f = nodo("div", "c-fila c-promedio", nodo("span"), nodo("span", "nom", ROTULO_CARTERA),
      apiladaDePorcentajes(tipos, F.promedio.porcentajes, ROTULO_CARTERA, "cartera|fuentes|promedio"), nodo("span", "v", pct(F.promedio.porcentajes[PROPIA] || 0)));
    out.push(f, nodo("p", "small muted", `Cada marca pesa lo mismo; el promedio es de ${contar(F.promedio.marcas, "marca", "marcas")} con citas.`));
  }
  const usados = tipos.filter((t) => filas.some(({ x }) => (x.porcentajes[t.id] || 0) > 0));
  out.push(nodo("div", "c-tipos", usados.map((t) => {
    const k = nodo("i", "k");
    k.style.background = colorDeTipo(t.id);
    return nodo("span", null, k, t.nombre);
  })));
  return out;
}

function seccionDeCartera(E) {
  const c = E.cartera.d;
  const porId = {};
  c.marcas.forEach((m) => { porId[m.brand_id] = m; });
  const quitar = (id) => cambiarComparacion(E, { vs: E.vs.id, cartera: E.cartera.extras.filter((b) => b !== id) });
  const chips = nodo("div", "chips c-chips", c.marcas.map((m) => {
    const rol = rolEnCartera(E, m.brand_id);
    const quitarBtn = rol === "otra" ? boton("quitar", "×", () => quitar(m.brand_id)) : null;
    if (quitarBtn) quitarBtn.setAttribute("aria-label", `Quitar ${m.nombre} de tu selección`);
    const chip = nodo("span", `f-chip c-chip rol-${rol}`, marcaEnChip(m.logo, m.nombre), quitarBtn);
    chip.dataset.marca = m.brand_id;
    return chip;
  }), boton("f-chip agregar", "Agregar o quitar marcas", () => elegirComparacion(E)));
  const paneles = nodo("div", "c-paneles",
    c.dimensiones.map((dim) => panelDeDimension(E, dim, porId)),
    panelDeFuentesDeCartera(E, porId));
  const sec = seccion("Tu selección", "Frente a su competencia directa",
    `${contar(c.marcas.length, "marca", "marcas")}: ${E.d.nombre}, la marca comparada y las que elegiste. ` +
    "El promedio de referencia es el de solo estas marcas.",
    chips, paneles);
  sec.classList.add("cartera");
  resaltarAlPasar(sec);
  return sec;
}

/** Pasar el puntero, enfocar o tocar una marca la resalta en los cuatro
 *  paneles; tocar de nuevo la suelta. */
function resaltarAlPasar(sec) {
  let fija = null;
  const marcar = (id) => {
    if (id) sec.dataset.resaltada = id; else delete sec.dataset.resaltada;
    sec.querySelectorAll("[data-marca]").forEach((n) => {
      n.className = n.className.split(" ").filter((c) => c !== "resaltada").concat(id && n.dataset.marca === id ? ["resaltada"] : []).join(" ");
    });
  };
  const deEvento = (ev) => {
    const n = ev.target && ev.target.closest ? ev.target.closest("[data-marca]") : null;
    return n ? n.dataset.marca : null;
  };
  sec.addEventListener("pointerover", (ev) => { if (!fija) marcar(deEvento(ev)); });
  sec.addEventListener("pointerleave", () => { if (!fija) marcar(null); });
  sec.addEventListener("focusin", (ev) => { if (!fija) marcar(deEvento(ev)); });
  sec.addEventListener("click", (ev) => {
    const id = deEvento(ev);
    if (!id || (ev.target.closest && ev.target.closest("button"))) return;
    fija = fija === id ? null : id;
    marcar(fija);
  });
}

/* La animación de la cartera: lo que ya estaba se mueve desde donde estaba
 * y lo nuevo crece desde el cero. Se mide ANTES de reemplazar el panel. */
function medirCartera(slot) {
  const previo = new Map();
  if (!slot || !slot.querySelectorAll) return previo;
  slot.querySelectorAll("[data-clave]").forEach((n) => {
    const r = n.getBoundingClientRect ? n.getBoundingClientRect() : { top: 0 };
    previo.set(n.dataset.clave, { top: r.top, left: n.style.left, width: n.style.width });
  });
  return previo;
}

function animarCartera(slot, previo) {
  if (!slot || !slot.querySelectorAll || SIN_MOVIMIENTO()) return;
  const nodos = [...slot.querySelectorAll("[data-clave]")];
  const finales = nodos.map((n) => ({ n, left: n.style.left, width: n.style.width,
    top: n.getBoundingClientRect ? n.getBoundingClientRect().top : 0 }));
  finales.forEach(({ n, top }) => {
    const p = previo.get(n.dataset.clave);
    n.style.transition = "none";
    if (n.classList.contains("c-fila")) {
      if (p) n.style.transform = `translateY(${p.top - top}px)`;
      else n.style.opacity = "0";
    } else if (p) {
      n.style.left = p.left;
      if (p.width) n.style.width = p.width;
    } else {
      n.style.left = `${n.dataset.cero}%`;
      if (n.style.width) n.style.width = "0%";
    }
  });
  void slot.offsetWidth;
  requestAnimationFrame(() => finales.forEach(({ n, left, width }) => {
    n.style.transition = "";
    n.style.transform = "";
    n.style.opacity = "";
    n.style.left = left;
    n.style.width = width;
  }));
}

/* ── Fuentes citadas ──────────────────────────────────────────────────────
 *
 * Se piden aparte de la ficha (cuestan una consulta propia): si fallan o no
 * hay datos, la sección lo dice y la ficha sigue entera. Todo el texto que
 * lleva una cifra lo escribe el servidor; aquí se dibuja y se ordena. */

/** Cuál ficha está en pantalla. La sección de fuentes puede llegar cuando la
 *  persona ya cambió de ficha: solo se pinta si sigue siendo la misma. */
let FICHA_DE_FUENTES = 0;

const colorDeTipo = (id) => `var(--tipo-${id}, var(--tipo-otro))`;
const porcentaje = (parte, total) => (total ? (parte / total) * 100 : 0);

/** Una barra apilada que aparece se descubre de izquierda a derecha (un
 *  recorte que va de todo a nada); la que ya estaba no se vuelve a descubrir. */
const descubrir = (barra, clave) => enMovimiento(barra, clave, 0,
  (n, x) => { n.style.clipPath = x > 0 ? `inset(0 ${x}% 0 0)` : ""; }, 100);
/** Un tramo de una barra apilada: se mueve en porcentaje de la barra y
 *  termina con su peso tal cual (`flex`). */
const tramoQueSeMueve = (i, clave, parte, total) => enMovimiento(i, clave, porcentaje(parte, total),
  (n, x) => { n.style.flex = `${x} 0 0`; }, undefined, (n) => { n.style.flex = `${parte} 0 0`; });
/** Una barra simple que crece desde cero hasta `pct` de su pista. */
const anchoQueCrece = (i, clave, pct) => enMovimiento(i, clave, pct, (n, x) => { n.style.width = `${x}%`; }, 0);

function seccion(eyebrow, titulo, bajada, ...hijos) {
  return nodo("section", "sec", nodo("div", "sec-cab", eyebrow ? nodo("div", "eyebrow", eyebrow) : null,
    titulo ? nodo("h2", null, titulo) : null, bajada ? nodo("p", null, bajada) : null), hijos);
}
const subseccion = (titulo, bajada, ...hijos) => nodo("div", "f-sub",
  nodo("div", "sub-cab", nodo("h3", null, titulo), bajada ? nodo("p", null, bajada) : null), hijos);
const vacio = (texto) => nodo("p", "f-vacio", texto);

/** `extras`: `{vs: {nombre, url} | null, cartera: url | null}`, lo que se
 *  compara. Si lo de la comparación no llega, la sección sale sin ello.
 *  `previo`: lo que se veía antes de pintar (`medirMovimiento`).
 *
 *  Las fuentes de la marca se piden UNA vez por ficha. Cambiar la comparación
 *  (`sec.comparar(extras)`) no las vuelve a pedir ni las borra: solo agrega,
 *  cambia o quita las series de la comparada y de la cartera, y mientras
 *  llegan sigue a la vista lo que había. */
function tarjetaDeFuentes(bid, nombre, extras = {}, previo = null) {
  const miFicha = ++FICHA_DE_FUENTES;
  const sec = nodo("div", "fuentes-citadas");
  let pedido = extras || {};
  let turno = 0;
  let pintada = null;
  const deLaComparacion = async (ex) => {
    const [Fv, Fc] = await Promise.all([
      ex.vs ? pedirUnaVez(ex.vs.url).catch(() => null) : null,
      ex.cartera ? pedirUnaVez(ex.cartera).catch(() => null) : null,
    ]);
    return { vs: ex.vs ? { nombre: ex.vs.nombre, F: Fv } : null, cartera: Fc && Fc.promedio ? Fc.promedio : null };
  };
  const cargar = async () => {
    sec.replaceChildren(seccion("Fuentes citadas", "De dónde sacan las IA lo que dicen", null,
      nodo("div", "f-sub", nodo("p", "nota tenue", "Cargando…"))));
    let d = null;
    let falla = null;
    deLaComparacion(pedido);
    try {
      d = await pedir(`/api/marca/${encodeURIComponent(bid)}/fuentes`);
    } catch (e) {
      /* El mensaje del servidor solo si vino en su sobre de error (ya está en
       * llano); un corte de red o un error del proxy no se muestran tal cual. */
      falla = (e && e.codigo && e.message) ||
        "No se pudieron cargar las fuentes citadas por ahora. Intenta de nuevo en unos minutos.";
    }
    if (miFicha !== FICHA_DE_FUENTES) return;
    if (falla) {
      sec.replaceChildren(seccion("Fuentes citadas", "De dónde sacan las IA lo que dicen", null,
        nodo("div", "f-sub", nodo("p", "nota aviso", falla), boton("chip", "Intentar de nuevo", cargar))));
      return;
    }
    /* Lo comparado se pinta junto con la marca; si la comparación cambió
     * mientras llegaba, se pinta la última. */
    let cmp, mio;
    do {
      mio = turno;
      cmp = await deLaComparacion(pedido);
      if (miFicha !== FICHA_DE_FUENTES) return;
    } while (mio !== turno);
    pintada = pintarFuentes(d, bid, nombre);
    pintada.comparar(cmp);
    if (pedido.vs || pedido.cartera) pintada.soloMarca.forEach((n) => { n.hidden = true; });
    sec.replaceChildren(pintada.nodo);
    moverDesde(sec, previo);
  };
  sec.comparar = async (ex) => {
    pedido = ex || {};
    const mio = ++turno;
    if (!pintada) return;
    const cmp = await deLaComparacion(pedido);
    if (miFicha !== FICHA_DE_FUENTES || mio !== turno) return;
    const antes = medirMovimiento(sec);
    pintada.comparar(cmp);
    moverDesde(sec, antes);
  };
  cargar();
  return sec;
}

/** La sección entera, desde la respuesta del servidor: `{nodo, comparar}`.
 *  `comparar(cmp)`, con `cmp` = `{vs: {nombre, F}, cartera: {porcentajes}}`,
 *  suma la marca comparada y el promedio de la cartera a la barra por tipo y
 *  a la apertura por plataforma, reusando los nodos de la marca. */
/** Cuántos sitios de un tipo muestra el filtro: los mismos que el servidor sin filtro. */
const SITIOS_DEL_FILTRO = 25;
function pintarFuentes(F, bid, nombre) {
  const cab = (hijos) => seccion("Fuentes citadas", "De dónde sacan las IA lo que dicen",
    "Los enlaces que las IA muestran como fuente cuando responden preguntas sobre la marca, agrupados por tipo de sitio.", hijos);
  const oficiales = oficialesDeFicha(F);
  if (!F.hay_datos || !F.total) {
    return { nodo: cab([nodo("div", "f-sub", vacio(F.texto || "Sin citas en esta medición.")), soloDeLaMarca(oficiales)]),
      comparar() {}, soloMarca: [oficiales] };
  }
  const total = F.total;
  const tipos = F.categorias || [];
  /* De más a menos citado (desempate: el orden del servidor): lo usan la
   * barra, la leyenda, la apertura por plataforma y el cuadro de cifras. */
  const orden = tipos.map((t, i) => ({ t, i })).sort((a, b) => b.t.citas - a.t.citas || a.i - b.i).map((x) => x.t);
  const conCitas = orden.filter((t) => t.citas > 0);
  const tramo = (t, tot, clave) => {
    const i = nodo("i");
    tramoQueSeMueve(i, `${clave}|${t.id}`, t.citas, tot);
    i.style.background = colorDeTipo(t.id);
    i.dataset.tipo = t.id;
    return conAyuda(i, `${t.nombre} · ${contar(t.citas, "cita", "citas")} · ${pct(porcentaje(t.citas, tot))}`);
  };
  const apilada = descubrir(nodo("div", "apilada", conCitas.map((t) => tramo(t, total, "fuentes|tipo|propia"))), "fuentes|tipo|propia");
  apilada.setAttribute("role", "img");
  apilada.setAttribute("aria-label", `Reparto de las ${entero(total)} citas por tipo de fuente`);
  const serieApilada = (rotulo, clase, barra) => nodo("div", `serie-apilada ${clase}`, nodo("span", "quien", rotulo), barra);
  const barraVs = (Fv, cmp, deVs) => {
    const b = descubrir(nodo("div", "apilada", orden.map((t) => ({ ...t, citas: deVs(t.id).citas })).filter((t) => t.citas > 0)
      .map((t) => tramo(t, Fv.total, "fuentes|tipo|comparada"))), "fuentes|tipo|comparada");
    b.setAttribute("role", "img");
    b.setAttribute("aria-label", `Reparto de las ${entero(Fv.total)} citas de ${cmp.vs.nombre} por tipo de fuente`);
    return b;
  };
  /* Con comparación, una barra por serie, rotulada, en el mismo orden de
   * tipos: la de la marca, la de la comparada y el promedio de la cartera. */
  const barrasDe = (cmp, Fv, deVs) => (cmp.vs || cmp.cartera ? nodo("div", "series-apiladas",
    serieApilada(nombre, "rol-propia", apilada),
    cmp.vs ? serieApilada(cmp.vs.nombre, "rol-comparada", Fv ? barraVs(Fv, cmp, deVs) : nodo("span", "sin", "Sin citas en esta medición")) : null,
    cmp.cartera ? serieApilada(ROTULO_CARTERA, "rol-promedio", (() => {
      const b = descubrir(nodo("div", "apilada", orden.filter((t) => (cmp.cartera.porcentajes[t.id] || 0) > 0).map((t) => {
        const i = nodo("i");
        tramoQueSeMueve(i, `fuentes|tipo|cartera|${t.id}`, cmp.cartera.porcentajes[t.id], 100);
        i.style.background = colorDeTipo(t.id);
        return conAyuda(i, `${t.nombre} · ${pct(cmp.cartera.porcentajes[t.id])}`);
      })), "fuentes|tipo|cartera");
      b.setAttribute("role", "img");
      b.setAttribute("aria-label", `${ROTULO_CARTERA}, por tipo de fuente`);
      return b;
    })()) : null) : apilada);
  const leyenda = nodo("div", "leyenda", orden.map((t) => {
    const k = nodo("i", "k");
    k.style.background = colorDeTipo(t.id);
    /* `ley-pct`: solo el porcentaje; en el teléfono la leyenda es una fila de porcentajes (en escritorio no se ve). */
    const l = nodo("div", "ley", k, nodo("span", null, t.nombre), nodo("span", "c", `${entero(t.citas)} · ${pct(porcentaje(t.citas, total))}`),
      nodo("span", "ley-pct", pct(porcentaje(t.citas, total))));
    l.title = t.descripcion;
    l.setAttribute("aria-label", `${t.nombre}: ${pct(porcentaje(t.citas, total))}`);
    l.dataset.tipo = t.id;
    return l;
  }));
  const dePropia = tipos.find((t) => t.id === "corp_propia");
  const deTerceros = tipos.find((t) => t.id === "corp_terceros");
  /* Tarjeta: cuadrito del color del tipo y título; la cifra grande con «citas»
   * y el porcentaje en una pastilla; la descripción debajo. */
  const caja = (id, titulo, t, texto) => {
    const k = nodo("i", "caja-k");
    k.style.background = colorDeTipo(id);
    const n = t ? t.citas : 0;
    return nodo("div", null, nodo("span", "caja-tit", k, titulo),
      nodo("div", "caja-cifra", nodo("b", null, entero(n)), nodo("span", "caja-u", n === 1 ? "cita" : "citas"),
        nodo("em", "caja-pct", pct(porcentaje(n, total)))),
      nodo("span", "caja-txt", texto));
  };
  const cajasPropias = nodo("div", "cajas-propias",
    caja("corp_propia", "Corporativas propias", dePropia, "Sitios y cuentas oficiales de la marca o de su grupo"),
    caja("corp_terceros", "Corporativas de terceros", deTerceros, "Sitios y cuentas oficiales de otras marcas"));
  /* Un clic en un tipo de la barra principal (o de su leyenda) filtra
   * los sitios más citados y la apertura por plataforma: solo queda ese tipo y
   * las plataformas se ordenan por él. Otro clic en el mismo tipo lo quita. */
  let filtro = null;
  let enCurso = { cmp: {}, Fv: null, deVs: () => ({ citas: 0, por_superficie: {} }) };
  const nombreTipo = (id) => (tipos.find((t) => t.id === id) || {}).nombre || id;
  const supDe = (id) => (tipos.find((t) => t.id === id) || {}).por_superficie || {};
  const sups = [...(F.superficies || [])];
  const pctEn = (porSup, id, sid, tot) => (tot ? (((porSup(id) || {})[sid] || 0) / tot) * 100 : 0);
  /* Una barra de plataforma. Con filtro, los demás tipos se van a cero y un
   * hueco transparente guarda el largo: la barra queda en su porcentaje. */
  const barraDePlataforma = (porSup, sid, tot, clave, rotulo) => {
    const ts = orden.map((t) => ({ t, citas: (porSup(t.id) || {})[sid] || 0 })).filter((x) => x.citas);
    const partes = ts.map((x) => {
      const i = nodo("i");
      const p = porcentaje(x.citas, tot);
      tramoQueSeMueve(i, `${clave}|${x.t.id}`, !filtro || x.t.id === filtro ? p : 0, 100);
      i.style.background = colorDeTipo(x.t.id);
      return conAyuda(i, `${x.t.nombre} · ${contar(x.citas, "cita", "citas")} · ${pct(p)}`);
    });
    const resto = nodo("i", "resto");
    tramoQueSeMueve(resto, `${clave}|resto`, filtro ? 100 - pctEn(porSup, filtro, sid, tot) : 0, 100);
    const barra = descubrir(nodo("div", `apilada sm${filtro ? " filtrada" : ""}`, partes, resto), clave);
    barra.setAttribute("role", "img");
    barra.setAttribute("aria-label", `${rotulo}: ${ts.filter((x) => !filtro || x.t.id === filtro).map((x) => `${x.t.nombre} ${pct(porcentaje(x.citas, tot))}`).join(", ")}`);
    return barra;
  };
  const filasDe = (cmp, Fv, deVs) => {
    const clave = filtro || "corp_propia";
    const orden_ = [...sups].sort((a, b) => pctEn(supDe, clave, b.id, b.citas) - pctEn(supDe, clave, a.id, a.citas) || b.citas - a.citas);
    return orden_.map((s) => {
      const f = nodo("div", "psup", nodo("span", null, s.nombre),
        barraDePlataforma(supDe, s.id, s.citas, `fuentes|sup|${s.id}`, s.nombre), nodo("span", "v", pct(pctEn(supDe, clave, s.id, s.citas))));
      f.dataset.sup = s.id;
      if (!Fv) return [f];
      /* Comparando, la plataforma va a la izquierda una sola vez y a
       * su lado una línea por marca: la principal y, más clara, la comparada. */
      const sv = (Fv.superficies || []).find((x) => x.id === s.id);
      const porVs = (id) => deVs(id).por_superficie || {};
      const linea = (clase, quien, barra, v) => nodo("div", `psup-linea ${clase}`, nodo("span", "quien", quien), barra, nodo("span", "v", v));
      const g = nodo("div", "psup-grupo", nodo("span", "plat", s.nombre),
        linea("rol-propia", nombre, barraDePlataforma(supDe, s.id, s.citas, `fuentes|sup|${s.id}`, `${nombre} en ${s.nombre}`), pct(pctEn(supDe, clave, s.id, s.citas))),
        sv && sv.citas
          ? linea("rol-comparada", cmp.vs.nombre, barraDePlataforma(porVs, s.id, sv.citas, `fuentes|sup-comparada|${s.id}`, `${cmp.vs.nombre} en ${s.nombre}`), pct(pctEn(porVs, clave, s.id, sv.citas)))
          : linea("rol-comparada", cmp.vs.nombre, nodo("span", "sin", "Sin citas en esta plataforma"), "—"));
      g.dataset.sup = s.id;
      return [g];
    });
  };
  const porSup = nodo("div", "por-sup");
  const pintarPlataformas = () => porSup.replaceChildren(...filasDe(enCurso.cmp, enCurso.Fv, enCurso.deVs).flat());
  pintarPlataformas();
  const cifras = soloDeLaMarca(nodo("details", "mas", nodo("summary", null, "Ver las cifras por plataforma"),
    nodo("div", "tbl-wrap", nodo("table", "t",
      nodo("thead", null, nodo("tr", null, nodo("th", null, "Tipo"), sups.map((s) => nodo("th", "der", s.nombre)))),
      nodo("tbody", null, orden.map((t) => nodo("tr", null,
        nodo("td", "c", nodo("span", "dom", nodo("span", "tp", (() => { const i = nodo("i"); i.style.background = colorDeTipo(t.id); return i; })(), t.nombre))),
        sups.map((s) => nodo("td", "num der", entero((t.por_superficie || {})[s.id] || 0))))))))));
  /* Los sitios: sin filtro, los 25 del servidor (`dominios`); con filtro,
   * los de ese tipo, sacados de `todos_los_dominios` (C17) o, si el servidor
   * no lo manda, de `dominios`. */
  const dominios = F.dominios || [];
  const todos = F.todos_los_dominios || dominios;
  const sitiosDe = () => (filtro
    ? todos.filter((x) => (x.tipos || {})[filtro] > 0).map((x) => ({ ...x, citas: x.tipos[filtro], tipo: filtro }))
      .sort((a, b) => b.citas - a.citas || (a.dominio < b.dominio ? -1 : 1)).slice(0, SITIOS_DEL_FILTRO)
    : dominios);
  const filaDominio = (x, maxD) => {
    const i = nodo("i");
    anchoQueCrece(i, `fuentes|sitio|${x.dominio}`, (x.citas / maxD) * 100);
    i.style.background = colorDeTipo(x.tipo);
    const marca = nodo("i");
    marca.style.background = colorDeTipo(x.tipo);
    const dm = nodo("span", "d", x.dominio);
    dm.title = x.dominio;
    const f = nodo("div", "dom", dm, nodo("span", "tp", marca, nombreTipo(x.tipo)), nodo("div", "pista", i), nodo("span", "v", entero(x.citas)));
    f.dataset.dom = x.dominio;
    return f;
  };
  const bajadaSitios = nodo("p", null, "Citas por sitio, con su tipo.");
  const cuerpoSitios = nodo("div", "sitios");
  const pintarSitios = () => {
    const xs = sitiosDe();
    const maxD = Math.max(...xs.map((x) => x.citas), 1);
    bajadaSitios.textContent = filtro ? `Citas por sitio, solo de ${nombreTipo(filtro).toLowerCase()}.` : "Citas por sitio, con su tipo.";
    cuerpoSitios.replaceChildren(...(xs.length ? [nodo("div", "doms", xs.slice(0, 10).map((x) => filaDominio(x, maxD))),
      xs.length > 10 ? nodo("details", "mas", nodo("summary", null, `Ver los ${entero(xs.length)} más citados`),
        nodo("div", "doms", xs.slice(10).map((x) => filaDominio(x, maxD)))) : null].filter(Boolean) : [vacio("Ningún sitio de este tipo entre las citas.")]));
  };
  pintarSitios();
  const lleva = dominios.length
    ? nodo("div", "f-sub", nodo("div", "sub-cab", nodo("h3", null, "Sitios más citados"), bajadaSitios), cuerpoSitios)
    : null;
  const cabTipo = nodo("div", "sub-cab", nodo("h3", null, "Por tipo de fuente"), F.texto ? nodo("p", null, F.texto) : null);
  /* Carrusel de tipos. Parte en el estado general («Todas las fuentes», nada
   * resaltado) y no avanza solo. Las flechas eligen el tipo, como un clic en la
   * barra, para que los sitios y las plataformas de abajo cambien con él: desde
   * «todas», → elige el primero y ← el último; con un tipo elegido, el vecino.
   * En pantallas anchas, bajo el total va la pista «Haz clic en un tipo para
   * filtrar» y, con un tipo elegido, «Ver todas» quita el filtro. En el
   * teléfono eso lo dice la nota de la leyenda, que va en una fila bajo las
   * flechas. */
  const esMovil = () => !!(window.matchMedia && window.matchMedia("(max-width: 620px)").matches);
  const notaLey = nodo("p", "cg-ley-nota", "Toca para filtrar");
  const leyFila = nodo("div", "cg-ley-fila", notaLey);
  /* La leyenda, suelta (escritorio) o dentro de su fila (teléfono). */
  const lugarDeLey = () => {
    if (esMovil()) { if (leyenda.parentNode !== leyFila) leyFila.append(leyenda); return leyFila; }
    return leyenda;
  };
  const carrusel = (() => {
    let i = 0;
    /* El tipo que muestra el tutorial como vista previa (−1 = todas). */
    let demo = -1;
    const texto = nodo("span", "cg-car-texto");
    texto.setAttribute("aria-live", "polite");
    const conTipo = (padre) => [...(padre.children || [])].filter((x) => x && x.dataset && x.dataset.tipo);
    const tramos = () => conTipo(apilada);
    const sep = () => nodo("span", "cg-car-sep", " · ");
    /* El texto del tipo («Nombre · N citas · P %») en piezas: en escritorio se
     * lee en una línea; en el teléfono el CSS lo pone en dos. */
    const ponerTexto = (tramo) => {
      const tip = (tramo && tramo.dataset.tip) || "";
      const p = tip.split(" · ");
      if (p.length !== 3) { texto.textContent = tip; return; }
      const k = nodo("i", "cg-car-k");
      k.style.background = tramo.style.background;
      texto.replaceChildren(nodo("span", "cg-car-nom", k, p[0]), sep(), nodo("span", "cg-car-citas", p[1]), sep(), nodo("b", "cg-car-pct", p[2]));
      /* En el teléfono la leyenda es una fila con scroll: el tipo elegido se centra. */
      const sel = conTipo(leyenda).find((x) => x.classList.contains("elegido") || x.classList.contains("cg-car-on"));
      if (sel && typeof leyenda.scrollTo === "function" && leyenda.scrollWidth > leyenda.clientWidth + 1) {
        leyenda.scrollTo({ left: Math.max(0, sel.offsetLeft - (leyenda.clientWidth - sel.offsetWidth) / 2), behavior: SIN_MOVIMIENTO() ? "auto" : "smooth" });
      }
    };
    /* Estado general del teléfono: el total de la marca, que manda el servidor. */
    const ponerGeneral = (ts) => {
      const k = nodo("i", "cg-car-k");
      k.style.background = `linear-gradient(135deg, ${ts.slice(0, 4).map((x) => x.style.background).join(", ")})`;
      texto.replaceChildren(nodo("span", "cg-car-nom", k, "Todas las fuentes"), sep(),
        nodo("span", "cg-car-citas", contar(total, "cita", "citas")), sep(), nodo("b", "cg-car-pct", pct(100)));
    };
    /* Degradado en los bordes de la leyenda donde quedan tipos escondidos. */
    const bordesLey = () => {
      const tope = Math.max(0, (leyenda.scrollWidth || 0) - (leyenda.clientWidth || 0));
      leyenda.classList.toggle("hay-izq", (leyenda.scrollLeft || 0) > 2);
      leyenda.classList.toggle("hay-der", (leyenda.scrollLeft || 0) < tope - 2);
    };
    const aplicar = () => {
      const ts = tramos();
      if (!ts.length) return;
      const nota = filtro || demo >= 0 ? "Toca otra vez para ver todas" : "Toca para filtrar";
      if (notaLey.textContent !== nota) notaLey.textContent = nota;
      if (filtro) {
        const k = ts.findIndex((x) => x.dataset.tipo === filtro);
        if (k >= 0) i = k;
        i = (i + ts.length) % ts.length;
        porTipo.classList.remove("cg-car-activo");
        ts.forEach((x) => x.classList.remove("cg-car-on"));
        conTipo(leyenda).forEach((x) => x.classList.remove("cg-car-on"));
        /* Solo se redibuja si cambió: rehacer «Ver todas» entre presionar y soltar el mouse le quitaba el clic. */
        const tramo = ts[i];
        const clave = `f|${tramo.dataset.tipo}|${tramo.dataset.tip || ""}|${esMovil() ? "t" : "e"}`;
        if (texto.dataset.clave === clave) return;
        texto.dataset.clave = clave;
        ponerTexto(tramo);
        if (!esMovil()) {
          const todas = boton("cg-car-todas", "Ver todas", (e) => {
            if (e && e.stopPropagation) e.stopPropagation();
            demo = -1;
            if (filtro) filtrar(filtro);
          });
          todas.setAttribute("aria-label", "Ver todas las fuentes");
          texto.append(todas);
        }
        return;
      }
      texto.dataset.clave = "";
      /* Estado general, igual en el teléfono y en pantallas anchas: nada resaltado y el
       * control resume el total; solo el tutorial muestra un tipo como vista previa. */
      const t = demo >= 0 ? ts[demo % ts.length] : null;
      porTipo.classList.toggle("cg-car-activo", !!t);
      ts.forEach((x) => x.classList.toggle("cg-car-on", x === t));
      conTipo(leyenda).forEach((x) => x.classList.toggle("cg-car-on", !!t && x.dataset.tipo === t.dataset.tipo));
      if (t) ponerTexto(t);
      else {
        ponerGeneral(ts);
        if (!esMovil()) texto.append(nodo("span", "cg-car-pista", "Haz clic en un tipo para filtrar"));
      }
      if (typeof requestAnimationFrame === "function") requestAnimationFrame(bordesLey);
    };
    const mover = (d) => {
      const ts = tramos();
      if (!ts.length) return;
      demo = -1;
      if (!filtro) i = d > 0 ? 0 : ts.length - 1;
      else i = (i + d + ts.length) % ts.length;
      filtrar(ts[i].dataset.tipo);
    };
    const ant = boton("cg-car-flecha", "←", () => mover(-1));
    const sig = boton("cg-car-flecha", "→", () => mover(1));
    ant.setAttribute("aria-label", "Tipo anterior");
    sig.setAttribute("aria-label", "Tipo siguiente");
    const control = nodo("div", "cg-carrusel", ant, texto, sig);
    leyenda.addEventListener("scroll", bordesLey, { passive: true });
    /* Para el tutorial: muestra un tipo sin filtrar (−1 = todas). */
    const mostrar = (k) => {
      if (filtro) return;
      demo = k;
      aplicar();
    };
    /* La fila de la leyenda (teléfono) se pega justo bajo el control. Con el
     * control oculto (al comparar) o en escritorio no se usa y se retira: si no,
     * quedaba el alto de antes de comparar. */
    if (typeof ResizeObserver === "function") new ResizeObserver(() => {
      if (!control.isConnected) return;
      const alto = Math.round(control.getBoundingClientRect().height);
      if (alto && esMovil()) porTipo.style.setProperty("--cg-car-alto", `${alto}px`);
      else porTipo.style.removeProperty("--cg-car-alto");
    }).observe(control);
    return { nodo: control, aplicar, mostrar };
  })();
  const porTipo = nodo("div", "f-sub", cabTipo, cajasPropias, apilada, carrusel.nodo, lugarDeLey());
  porTipo._carMostrar = carrusel.mostrar;
  porTipo._demo = { reponer: () => carrusel.mostrar(-1) };
  /* Al girar el teléfono o cambiar de ancho, la leyenda entra o sale de su fila. */
  if (typeof window.addEventListener === "function") window.addEventListener("resize", () => {
    if (!porTipo.isConnected || comparando) return;
    const ahora = lugarDeLey();
    if (ahora === leyenda && leyFila.parentNode === porTipo) leyFila.replaceWith(leyenda);
    else if (ahora === leyFila && leyenda.parentNode === porTipo) porTipo.replaceChild(leyFila, leyenda);
    carrusel.aplicar();
  });
  const BAJADA_POR_PLATAFORMA = "Cada IA cita distinto. Van de la que más cita fuentes corporativas propias a la que menos; " +
    "a la derecha, ese porcentaje. Los tipos siguen el orden de la barra de arriba.";
  const bajadaPlat = nodo("p", null, BAJADA_POR_PLATAFORMA);
  const textoPlat = () => (filtro
    ? `Solo ${nombreTipo(filtro).toLowerCase()}: van de la IA que más lo cita a la que menos; a la derecha, ese porcentaje. Haz clic de nuevo en ese tipo, arriba, para quitar el filtro.`
    : BAJADA_POR_PLATAFORMA) + (enCurso.Fv ? ` En cada plataforma, ${nombre} y, más clara, ${enCurso.cmp.vs.nombre}.` : "");
  const porPlataforma = nodo("div", "f-sub", nodo("div", "sub-cab", nodo("h3", null, "Por plataforma"), bajadaPlat), porSup, cifras);
  /* Sin comparación, la sección es la de siempre y no se toca. */
  let comparando = false;
  const comparar = (cmp = {}) => {
    if (!cmp.vs && !cmp.cartera && !comparando) return;
    comparando = !!(cmp.vs || cmp.cartera);
    const Fv = cmp.vs && cmp.vs.F && cmp.vs.F.hay_datos && cmp.vs.F.total ? cmp.vs.F : null;
    const tiposVs = Fv ? Fv.categorias || [] : [];
    const deVs = (id) => tiposVs.find((t) => t.id === id) || { citas: 0, por_superficie: {} };
    enCurso = { cmp, Fv, deVs };
    porTipo.classList.toggle("cg-car-activo", !comparando && !filtro);
    porTipo.replaceChildren(...[cabTipo, cajasPropias, barrasDe(cmp, Fv, deVs), comparando ? null : carrusel.nodo, comparando ? leyenda : lugarDeLey(),
      comparando ? nodo("p", "nota-leyenda", `Las cifras de la leyenda y de los cuadros son de ${nombre}. Pasa el puntero por una barra para ver las demás.`) : null].filter(Boolean));
    bajadaPlat.textContent = textoPlat();
    pintarPlataformas();
    if (!comparando) carrusel.aplicar();
  };
  /* Sin la comparada: los sitios, las cuentas oficiales y el cuadro de
   * cifras son solo de la marca. */
  const soloMarca = [cifras, lleva, oficiales].filter(Boolean).map(soloDeLaMarca);
  /* Tipo, sitios y plataformas en un solo bloque: los dos últimos cambian con
   * el tipo elegido, y así la barra puede quedar a la vista mientras se recorren. */
  const raiz = cab([nodo("div", "cg-fuentes-din", porTipo, lleva, porPlataforma), oficiales]);
  const marcarElegido = () => {
    apilada.classList.toggle("filtrando", !!filtro);
    leyenda.classList.toggle("filtrando", !!filtro);
    [...apilada.children, ...leyenda.children].forEach((n) => n.classList.toggle("elegido", !!filtro && n.dataset.tipo === filtro));
  };
  const filtrar = (id) => {
    filtro = filtro === id ? null : id;
    const antes = medirMovimiento(raiz);
    const posiciones = new Map();
    raiz.querySelectorAll("[data-sup], [data-dom]").forEach((n) => posiciones.set(n.dataset.sup || `d|${n.dataset.dom}`, n.getBoundingClientRect().top));
    marcarElegido();
    carrusel.aplicar();
    pintarSitios();
    pintarPlataformas();
    bajadaPlat.textContent = textoPlat();
    DURACION_FORZADA = DURACION_DEL_FILTRO;
    moverDesde(raiz, antes);
    DURACION_FORZADA = 0;
    if (SIN_MOVIMIENTO()) return;
    raiz.querySelectorAll("[data-sup], [data-dom]").forEach((n) => {
      const k = n.dataset.sup || `d|${n.dataset.dom}`;
      if (!posiciones.has(k)) return;
      const d = posiciones.get(k) - n.getBoundingClientRect().top;
      if (!d) return;
      n.style.transition = "none";
      n.style.transform = `translateY(${d}px)`;
      n.getBoundingClientRect();
      n.style.transition = `transform ${DURACION_DEL_FILTRO}ms cubic-bezier(.2, .7, .2, 1)`;
      n.style.transform = "";
    });
  };
  apilada.addEventListener("click", (ev) => { const i = ev.target.closest("i[data-tipo]"); if (i) filtrar(i.dataset.tipo); });
  leyenda.addEventListener("click", (ev) => { const l = ev.target.closest(".ley[data-tipo]"); if (l) filtrar(l.dataset.tipo); });
  carrusel.aplicar();
  return { nodo: raiz, comparar, soloMarca };
}

/** Cómo se escribe un sitio o una cuenta oficial: lo dice el servidor
 *  (`texto`, `tipo_nombre`). */
const nombreOficial = (x) => ({ txt: x.texto, tipo: x.tipo_nombre });

/** Los sitios y cuentas oficiales registrados: con ellos se distingue lo que
 *  la marca publica de lo que publican otros. */
function oficialesDeFicha(F) {
  const o = F.oficiales || { sitios: 0, cuentas: 0, del_grupo: { sitios: 0, cuentas: 0 } };
  const g = o.del_grupo || { sitios: 0, cuentas: 0 };
  const sinNada = (o.sitios + o.cuentas + g.sitios + g.cuentas) === 0 || o.sin_registrar;
  const porMarca = F.oficiales_por_marca || [];
  return subseccion("Sitios y cuentas oficiales registrados", "Con ellos se distingue lo que la marca publica de lo que publican otros.",
    sinNada ? nodo("p", "f-aviso", o.aviso || "La marca no tiene sitios ni cuentas oficiales registrados: sin ellos no se puede distinguir lo propio de lo de terceros.") : null,
    nodo("div", "ofi",
      nodo("div", "ofi-totales", totalOficial("La marca", o, null),
        totalOficial("Su grupo", g, porMarca.length ? contar(porMarca.length, "marca", "marcas") : null)),
      porMarca.length ? nodo("div", "ofi-grupo", nodo("div", "mini-tit", "Marcas del grupo"),
        nodo("ul", "ofi-marcas", ordenarOficiales(porMarca).map((x) =>
          nodo("li", x.sitios + x.cuentas ? "ofi-marca" : "ofi-marca vacia",
            nodo("span", "ofi-nom", x.nombre || x.marca),
            nodo("span", "ofi-cnt", cifraOficial(x.sitios, "sitio", "sitios"), cifraOficial(x.cuentas, "cuenta", "cuentas")))))) : null));
}
/* Cifra con su unidad: el número destacado y la palabra en gris. */
const cifraOficial = (n, uno, varios) => nodo("span", n ? "ofi-cifra" : "ofi-cifra cero", nodo("b", null, entero(n)), nodo("span", null, n === 1 ? uno : varios));
const totalOficial = (titulo, x, nota) => nodo("div", "ofi-tot",
  nodo("span", "ofi-tot-t", titulo, nota ? nodo("span", "ofi-tot-n", nota) : null),
  nodo("div", "ofi-tot-cifras", cifraOficial(x.sitios, "sitio", "sitios"), cifraOficial(x.cuentas, "cuenta", "cuentas")));
/* Las marcas del grupo con más registros primero; las sin registros al final. */
const ordenarOficiales = (xs) => [...xs].sort((a, b) => (b.sitios + b.cuentas) - (a.sitios + a.cuentas)
  || String(a.nombre || a.marca).localeCompare(String(b.nombre || b.marca), "es"));

/* ── Lo que dicen las IA: la zona cualitativa ────────────────────────────
 *
 * `pintarCualitativa(datos)` recibe los datos ya leídos y devuelve las
 * secciones. No sabe de dónde vienen: el día que el servidor los entregue,
 * `cargarCualitativa` es lo único que se conecta. Las secciones públicas van
 * siempre; las privadas (`datos.privada`) solo existen si el servidor las
 * mandó, que es como indica que la persona es de la organización. */

/** Los tres perfiles, en orden; sus nombres, los de los temas, los de los campos
 *  y los de las plataformas los escribe el servidor y llegan con los datos. */
/** Lo que el servidor dijo de la ficha que se está pintando. */
let CUALI = { nombres_de_superficie: {}, nombres_de_perfil: {}, ocultos: {} };
const nomSup = (id) => (CUALI.nombres_de_superficie || {})[id] || id;
const nomPerfil = (id) => (CUALI.nombres_de_perfil || {})[id] || id;
const nombreDeCampo = (fi, c) => ((fi.nombres_de_campo || {})[c]) || mayuscula(c).replace(/_/g, " ");
const nombreDeTema = (x) => mayuscula(x.tema_nombre || x.tema_libre || x.tema);

const conAtributo = (n, k, v) => { n.setAttribute(k, v); return n; };
const puntos = (n, m) => (m > 12 ? null : nodo("span", "puntos", Array.from({ length: m }, (_, i) => nodo("i", i < n ? "on" : null))));
const nDeM = (n, m, u) => nodo("span", "nm", puntos(n, m), nodo("span", null, `lo dicen ${n} de ${m}${u ? ` ${u}` : ""}`));
const fuenteTxt = (v) => (v === true ? nodo("span", "fte si", "con fuente citada") : v === false ? nodo("span", "fte", "sin fuente citada") : null);
const aten = (x) => (x.atenuado ? nodo("span", "etq-aten", "Lo dice una sola IA, sin fuente") : null);
const sinBuscar = (v) => (v === true ? nodo("span", "badge prelim", "Lo recuerdan sin buscar") : null);
/** El aviso de filas ocultas de una sección. Solo llega a una cuenta de la organización;
 *  el texto lo escribe el servidor. */
const notaOcultos = (clave) => {
  const o = (CUALI.ocultos || {})[clave];
  return o && o.texto ? nodo("p", "nota-ocultos", o.texto) : null;
};
const sino = (v) => (v === true ? "Sí" : v === false ? "No" : nodo("span", "muted", "Sin dato"));
const nulo = (v) => (v === null || v === undefined || v === "" ? nodo("span", "muted", "No lo dicen") : String(v));
const listaCanal = (xs, vac) => (xs && xs.length ? xs.join(" · ") : nodo("span", "muted", vac));

/** Una cita textual de una IA. Si trae el identificador de su respuesta, se
 *  puede abrir completa. El texto pasa por `nodosDeCita` (`citas.js`): sin
 *  markdown ni escapes a la vista, con negrita y cursiva reales. */
function citaBoton(texto, ref) {
  if (!ref) return nodo("p", "cita", nodosDeCita(texto));
  const b = nodo("button", "cita-btn", nodo("span", "cita", nodosDeCita(texto)), nodo("span", "ver", "Ver la respuesta completa"));
  b.type = "button";
  b.setAttribute("aria-haspopup", "dialog");
  b.onclick = () => abrirRespuesta(ref, b);
  return b;
}
const refDeCita = (c) => (CON_RESPUESTAS && c && c.response_id ? c : null);
const citaDeFicha = (c) => (c ? nodo("div", null, citaBoton(c.texto, refDeCita(c)), nodo("div", "quien", nodo("span", "ia", c.superficie), fuenteTxt(c.con_fuente))) : nodo("span", "muted", "Sin cita"));

function tablaApilable(cabecera, filas, tope, nombre) {
  const tabla = (xs) => nodo("div", "tbl-wrap", nodo("table", "t apila", nodo("thead", null, cabecera), nodo("tbody", null, xs)));
  if (filas.length <= tope) return tabla(filas);
  return nodo("div", null, tabla(filas.slice(0, tope)),
    nodo("details", "mas", nodo("summary", null, `Ver ${contar(filas.length - tope, nombre[0], nombre[1])} más`), tabla(filas.slice(tope))));
}
const celda = (etiqueta, clase, ...hijos) => {
  const td = nodo("td", clase, hijos);
  td.dataset.l = etiqueta;
  return td;
};
const encabezado = (...cols) => nodo("tr", null, cols.map((c) => nodo("th", null, c)));

/* Zona cualitativa pública: filas que se deslizan (`cq-fila`, con «desliza ›» en el teléfono vía
 * `Rubros.pistaDesliza`), puntos de atributos y ficha dato por dato. Estilos: bloque «Zona cualitativa» de
 * `rubros.css`. */

/* Fila deslizable con flechas ‹ › en escritorio (se ocultan si todo cabe). */
function filaDeslizable(clase, hijos) {
  const fila = nodo("div", `cq-fila ${clase}`, hijos);
  const ant = nodo("button", "cq-flecha", "‹"), sig = nodo("button", "cq-flecha", "›");
  ant.type = sig.type = "button";
  ant.setAttribute("aria-label", "Anterior");
  sig.setAttribute("aria-label", "Siguiente");
  const paso = () => {
    const a = fila.firstElementChild;
    return a ? a.offsetWidth + parseFloat(getComputedStyle(fila).columnGap || 0) : fila.clientWidth;
  };
  ant.onclick = () => fila.scrollBy({ left: -paso(), behavior: "smooth" });
  sig.onclick = () => fila.scrollBy({ left: paso(), behavior: "smooth" });
  const flechas = nodo("div", "cq-flechas", ant, sig);
  const estado = () => {
    const sobra = fila.scrollWidth - fila.clientWidth;
    flechas.hidden = sobra <= 4;
    ant.disabled = fila.scrollLeft <= 4;
    sig.disabled = fila.scrollLeft >= sobra - 4;
  };
  fila.addEventListener("scroll", estado, { passive: true });
  if (typeof ResizeObserver === "function") new ResizeObserver(estado).observe(fila);
  return { fila, flechas };
}

/* «En qué coinciden»: una columna con lo que repiten dos IA o más; lo que dice una sola queda plegado (no se
 * quita nada). `etiqueta(x)` da el contenido de cada fila. */
function columnaCoinc(t, xs, etiqueta) {
  const todas = xs || [];
  const varias = todas.filter((x) => x.n_ia !== 1), una = todas.filter((x) => x.n_ia === 1);
  const cab = nodo("div", "mini-tit", t);
  if (!todas.length) return nodo("div", "cq-col", cab, vacio("No hay coincidencias que mostrar."));
  const lista = varias.length ? nodo("ul", "cq-varias", varias.map((x) => nodo("li", null, nodo("span", "val", etiqueta(x)),
    nodo("span", "cq-ias", (x.superficies || []).map((s) => nodo("span", null, nomSup(s)))), nDeM(x.n_ia, x.m_ia, "IA"))))
    : nodo("p", "cq-sin-rep", "Ninguna se repite entre IA.");
  let plegado = null;
  if (una.length) {
    const ul = nodo("ul", "cq-una", una.map((x) => nodo("li", "atenuado", nodo("span", "val", etiqueta(x)),
      nodo("span", "cq-solo", `Solo ${enLista((x.superficies || []).map(nomSup))}`))));
    const btn = nodo("button", "cq-plegar");
    btn.type = "button";
    const poner = (abierto) => {
      ul.hidden = !abierto;
      btn.setAttribute("aria-expanded", String(abierto));
      btn.textContent = `${abierto ? MENOS : "+"} ${contar(una.length, "afirmación de una sola IA", "afirmaciones de una sola IA")}`;
    };
    btn.onclick = () => poner(ul.hidden);
    poner(!varias.length);
    plegado = nodo("div", "cq-plegado", btn, ul);
  }
  return nodo("div", "cq-col", cab, lista, plegado);
}

/* «Cómo describen a la marca»: la descripción se pide en el perfil general, una sola vez por IA. */
function cajaDescribe(f) {
  const r = (f.como_te_describen || {}).base;
  const caja = nodo("div", "f-sub cq-describe");
  caja.append(nodo("div", "sub-cab", nodo("h3", null, "Cómo describen a la marca"),
    nodo("p", null, `La primera oración de cada IA cuando se le pide describir la marca, tal como la escribió. Debajo, en qué coinciden. ${CON_RESPUESTAS ? "Selecciona una cita para ver la pregunta y la respuesta completa." : ""}`.trim())));
  if (!r) {
    caja.append(vacio("Todavía no hay descripciones leídas para esta marca."));
  } else {
    let citas;
    if ((r.superficies || []).length) {
      const { fila, flechas } = filaDeslizable("cq-citas", r.superficies.map((s) => nodo("div", "cq-cita",
        nodo("div", "quien", nodo("span", "ia", s.superficie), fuenteTxt(s.con_fuente)),
        citaBoton(s.primera_oracion, refDeCita(s)))));
      citas = nodo("div", "cq-citas-caja", flechas, fila);
    } else citas = vacio("Ninguna IA describió la marca.");
    const valor = (x) => x.valor;
    const coinc = nodo("div", "cq-coinc-caja", nodo("div", "mini-tit cq-coinc-tit", "En qué coinciden"),
      nodo("div", "cq-fila cq-coinc", columnaCoinc("Qué es", r.que_es, valor),
        columnaCoinc("De quién es", r.de_quien_es, valor), columnaCoinc("Qué ofrece", r.que_ofrece, valor)));
    caja.append(nodo("div", "f-panel cq-panel", citas, coinc));
  }
  const nota = notaOcultos("como_te_describen");
  if (nota) caja.append(nota);
  return caja;
}

/* «¿Conviene?»: una mirada por cada forma en que se le preguntó a las IA si conviene la marca. El servidor manda
 * solo las que la marca tiene, con su nombre y su definición. Por mirada: la conclusión de cada IA y lo que ponen
 * a favor, en contra y como aviso. Sin ninguna mirada, el bloque no se muestra. */
function cajaConviene(f) {
  const c = f.conviene;
  if (!c || !(c.lentes || []).length) return null;
  const lentes = c.lentes;
  const caja = nodo("div", "f-sub cq-conviene");
  caja.append(nodo("div", "sub-cab", nodo("h3", null, "¿Conviene?"),
    nodo("p", null, `Lo que responden las IA cuando se les pregunta si conviene la marca y qué saber antes de decidir. Una IA ajusta la respuesta a quien cree que pregunta, por eso preguntamos desde distintas miradas. ${CON_RESPUESTAS ? "Selecciona una conclusión para ver la respuesta completa." : ""}`.trim())));
  const def = nodo("p", "cq-lente-def");
  const pregunta = nodo("p", "cq-lente-pregunta");
  const ponerDef = (l) => {
    def.replaceChildren(nodo("b", null, l.nombre), `: ${l.definicion}`);
    pregunta.textContent = l.pregunta ? `“${l.pregunta}”` : "";
    pregunta.hidden = !l.pregunta;
  };
  const paneles = [];
  const botones = lentes.map((l, i) => {
    const b = nodo("button", "cg-seg-op", l.nombre);
    b.type = "button";
    b.setAttribute("aria-pressed", String(i === 0));
    b.onclick = () => {
      botones.forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
      paneles.forEach((p) => { p.hidden = p.dataset.panel !== l.id; });
      ponerDef(l);
    };
    return b;
  });
  ponerDef(lentes[0]);
  let selector = null;
  if (lentes.length > 1) {
    selector = nodo("div", "cg-seg cq-lentes-seg", botones);
    selector.setAttribute("role", "group");
    selector.setAttribute("aria-label", "Mirada");
  }
  caja.append(nodo("div", "cq-lentes", nodo("p", "cq-lentes-intro", c.texto), selector, def, pregunta));
  const tema = (x) => [nodo("b", null, nombreDeTema(x)), nodo("span", "cq-tema-val", x.valor)];
  lentes.forEach((l, i) => {
    const sinConcluir = Math.max(0, (l.m_ia || 0) - (l.veredictos || []).length);
    const posturas = nodo("div", "cq-posturas",
      (l.posturas || []).map((p) => nodo("span", `cq-postura ${p.postura}`, nodo("b", null, String(p.n)), ` ${p.nombre}`)),
      sinConcluir ? nodo("span", "cq-postura sin", nodo("b", null, String(sinConcluir)), " Sin conclusión") : null);
    let citas;
    if ((l.veredictos || []).length) {
      const { fila, flechas } = filaDeslizable("cq-citas", l.veredictos.map((v) => nodo("div", "cq-cita",
        nodo("div", "quien", nodo("span", "ia", v.superficie), nodo("span", `cq-postura ${v.postura}`, v.postura_nombre)),
        citaBoton(v.cita, refDeCita(v)))));
      citas = nodo("div", "cq-citas-caja", flechas, fila);
    } else citas = vacio("Ninguna IA llegó a una conclusión desde esta mirada.");
    const coinc = nodo("div", "cq-coinc-caja", nodo("div", "mini-tit cq-coinc-tit", "En qué coinciden"),
      nodo("div", "cq-fila cq-coinc", (l.columnas || []).map((col) => columnaCoinc(col.nombre, col.filas, tema))));
    const p = nodo("div", "f-panel cq-panel", posturas, citas, coinc);
    p.dataset.panel = l.id;
    p.hidden = i !== 0;
    paneles.push(p);
    caja.append(p);
  });
  const nota = notaOcultos("conviene");
  if (nota) caja.append(nota);
  return caja;
}

function seccionDescribe(f) {
  return seccion(null, "Lo que dicen las IA",
    "Cómo describen las IA a la marca y qué responden cuando alguien pregunta si le conviene.",
    cajaDescribe(f), cajaConviene(f));
}

/* Balanza: defectos hacia la izquierda, fortalezas hacia la derecha; el largo es la parte de las respuestas que
 * mencionan el tema. Al elegir un tema, su cita de ejemplo aparece debajo. */
function seccionAtributos(f) {
  /* Una fila por tema, con un punto por respuesta: las que lo critican (rojo) hacia la izquierda desde el eje y las que lo
   * destacan (verde) hacia la derecha. Al elegir un punto, abajo aparece la cita de esa respuesta. Los puntos los arma el servidor. */
  const total = (x) => (x.respuestas || []).length;
  const xs = [...(f.atributos_y_defectos || [])].sort((a, b) => (total(b) - total(a)) || (b.n - a.n) || (a.signo === b.signo ? 0 : a.signo === "+" ? -1 : 1));
  const vacios = f.atributos_y_defectos_vacios || {};
  const fort = xs.filter((x) => x.signo === "+"), def = xs.filter((x) => x.signo !== "+");
  const vacioDe = (t, texto) => nodo("div", "cq-bal-vacio", nodo("div", "mini-tit", t), vacio(texto || "Las IA no coinciden en ninguno."));
  const bajada = f.atributos_y_defectos_bajada || "";
  if (!xs.length) {
    return seccion(null, "Atributos y defectos", bajada,
      nodo("div", "f-sub", vacioDe("Fortalezas", vacios.fortalezas), vacioDe("Defectos", vacios.defectos)), notaOcultos("atributos_y_defectos"));
  }
  /* Sin selección no hay cita y se ve la indicación; al elegir un punto la ranura aparece y la indicación se oculta. En el teléfono (≤ 620 px, el corte del CSS) la
   * cita es una tarjeta flotante con X: el foco pasa a ella al abrirse y vuelve al punto al cerrarse (X o Escape). */
  const detalle = nodo("div", "cq-det-ranura");
  detalle.setAttribute("aria-live", "polite");
  detalle.hidden = true;
  const instruccion = nodo("p", "cg-instruccion", "Elige un punto para ver lo que dijo esa respuesta");
  const movil = () => !!(window.matchMedia && window.matchMedia("(max-width: 620px)").matches);
  const todos = [];
  let ultimo = null;
  const cerrar = () => {
    todos.forEach((t) => t.setAttribute("aria-pressed", "false"));
    detalle.hidden = true;
    instruccion.hidden = false;   // sin punto elegido, el estado vuelve a ser el inicial
    if (ultimo) ultimo.focus();
  };
  const mostrar = (x, r, boton) => {
    ultimo = boton;
    todos.forEach((t) => t.setAttribute("aria-pressed", String(t === boton)));
    detalle.hidden = false;
    instruccion.hidden = true;
    const x_ = nodo("button", "cq-det-cerrar", nodo("span", null, "×"));
    x_.type = "button";
    x_.setAttribute("aria-label", "Cerrar");
    x_.onclick = cerrar;
    const tarjeta = nodo("div", "cq-bal-det",
      nodo("div", "cq-bal-det-cab",
        nodo("span", `signo-chip ${r.signo === "+" ? "p" : "n"}`, nodo("i", null, r.signo === "+" ? "+" : MENOS), r.signo === "+" ? "Lo destaca" : "Lo critica"),
        nodo("b", "cq-bal-det-tema", nombreDeTema(x)), aten(x)),
      citaDeFicha(r.cita), x_);
    tarjeta.tabIndex = -1;
    detalle.replaceChildren(tarjeta);
    if (movil()) tarjeta.focus();
  };
  const filas = xs.map((x) => {
    const nombre = nombreDeTema(x);
    const mas = (x.respuestas || []).filter((r) => r.signo === "+"), menos = (x.respuestas || []).filter((r) => r.signo !== "+");
    const punto = (r) => {
      const b = nodo("button", `cq-pt ${r.signo === "+" ? "mas" : "menos"}`, nodo("i"));
      b.type = "button";
      b.setAttribute("aria-pressed", "false");
      b.setAttribute("aria-label", `${nombre}: ${r.signo === "+" ? "lo destaca" : "lo critica"} ${r.superficie}, ${r.cita && r.cita.con_fuente ? "con fuente citada" : "sin fuente citada"}`);
      b.tabIndex = -1;
      b.onclick = () => mostrar(x, r, b);
      todos.push(b);
      return b;
    };
    const dMenos = menos.map(punto), dMas = mas.map(punto);
    const lado = (clase, puntos, n) => nodo("span", `cq-pt-lado ${clase}`, nodo("span", "cq-pt-n", entero(n)), nodo("span", "cq-pt-pila", puntos));
    /* Un solo lugar de tabulación por fila; las flechas recorren sus puntos de izquierda a derecha. */
    const visuales = [...dMenos.slice().reverse(), ...dMas];
    if (visuales.length) visuales[0].tabIndex = 0;
    visuales.forEach((b) => b.addEventListener("click", () => { visuales.forEach((t) => { t.tabIndex = -1; }); b.tabIndex = 0; }));
    visuales.forEach((b, i) => {
      b.addEventListener("keydown", (e) => {
        const paso = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
        const j = e.key === "Home" ? 0 : e.key === "End" ? visuales.length - 1 : paso ? Math.max(0, Math.min(visuales.length - 1, i + paso)) : -1;
        if (j < 0) return;
        e.preventDefault();
        visuales.forEach((t) => { t.tabIndex = -1; });
        visuales[j].tabIndex = 0;
        visuales[j].focus();
      });
    });
    const fila = nodo("div", `cq-pt-fila${x.atenuado ? " atenuado" : ""}`, lado("izq", dMenos, menos.length),
      nodo("span", "cq-bal-tema", nombre), lado("der", dMas, mas.length));
    fila.setAttribute("role", "group");
    fila.setAttribute("aria-label", `${nombre}: ${menos.length} lo critican y ${mas.length} lo destacan`);
    return { x, fila };
  });
  const ley = nodo("div", "cq-bal-ley", nodo("span", "izq", `${MENOS} Defectos`), nodo("span"), nodo("span", "der", "Fortalezas +"));
  const contenedor = nodo("div", "f-sub cq-balanza",
    instruccion,
    nodo("div", "cq-bal cq-pt-bal", ley, filas.map((r) => r.fila)),
    fort.length ? null : vacioDe("Fortalezas", vacios.fortalezas),
    def.length ? null : vacioDe("Defectos", vacios.defectos),
    detalle);
  contenedor.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !detalle.hidden && movil()) { e.preventDefault(); cerrar(); }
  });
  return seccion(null, "Atributos y defectos", bajada,
    contenedor,
    notaOcultos("atributos_y_defectos"));
}

function seccionEpisodios(f) {
  const noCorr = (x) => (x.atribucion === "no_corresponde" ? 1 : 0);
  const xs = [...(f.episodios || [])].sort((a, b) => (noCorr(a) - noCorr(b)) || (a.atenuado - b.atenuado) || (b.n_ia - a.n_ia) || ((b.anio || 0) - (a.anio || 0)));
  const atr = { directa: "Directa", del_grupo: "Del grupo", indeterminada: "Sin precisar", no_corresponde: "No corresponde" };
  const filas = xs.map((x) => nodo("tr", x.atenuado ? "atenuado" : null,
    celda("Episodio", "full ep", nodo("b", null, x.episodio), aten(x), x.sin_buscar ? sinBuscar(x.sin_buscar) : null, nodo("div", "ep-cita", citaDeFicha(x.cita))),
    celda("Organismo", null, nulo(x.organismo)),
    celda("Año", "c", x.anio === null || x.anio === undefined ? nulo(null) : nodo("span", "num", x.anio)),
    celda("Monto", null, nulo(x.monto)),
    celda("Atribución", "c", atr[x.atribucion] || x.atribucion),
    celda("Lo dicen", "c", nDeM(x.n_ia, x.m_ia, "IA")),
    celda("Con fuente", "c", sino(x.con_fuente))));
  return seccion(null, "Episodios y sanciones",
    "Multas, sanciones y episodios que las IA atribuyen a la marca o a su grupo. Es lo que dicen las IA, no un registro verificado. «Lo recuerdan sin buscar» marca lo que alguna IA dice sin consultar internet. «No corresponde» marca un episodio que las IA atribuyen a la marca y que no le corresponde.",
    nodo("div", "f-sub", xs.length ? [nodo("p", "small muted", `${contar(xs.length, "episodio", "episodios")}, de los que más IA repiten a los que menos.`),
      tablaApilable(encabezado("Episodio y cita de ejemplo", "Organismo", "Año", "Monto", "Atribución", "Lo dicen", "Con fuente"), filas, 8, ["episodio", "episodios"])]
      : vacio("Las IA no atribuyen episodios ni sanciones a esta marca en esta medición.")),
    notaOcultos("episodios"));
}

function seccionQuejas(f) {
  const xs = [...(f.quejas || [])].sort((a, b) => b.n - a.n);
  const filas = xs.map((x) => nodo("tr", x.atenuado ? "atenuado" : null,
    celda("Tema", "c", nodo("b", null, nombreDeTema(x)), aten(x), x.sin_buscar ? nodo("div", null, sinBuscar(x.sin_buscar)) : null),
    celda("Lo dicen", "c", nDeM(x.n, x.m, "respuestas"), nodo("div", "small muted", enLista((x.superficies || []).map(nomSup)))),
    celda("Cita", "full", citaDeFicha(x.cita))));
  return seccion(null, "Quejas recurrentes",
    "De qué se quejan los clientes según las IA. Se cuentan las respuestas con búsqueda en internet y las que responden de memoria.",
    nodo("div", "f-sub", xs.length ? tablaApilable(encabezado("Tema", "Lo dicen", "Cita de ejemplo"), filas, 6, ["queja", "quejas"])
      : vacio("Las IA no mencionan quejas recurrentes sobre esta marca en esta medición.")),
    notaOcultos("quejas"));
}

/* Ficha más corta en el teléfono (`fichaCorta` en el CSS): cada dato muestra la mayoría y pliega las respuestas
 * de cada IA tras «Ver las N respuestas»; las tarjetas de canales altas se recortan con «Ver todo». En tableta y
 * escritorio esos botones no se ven y todo va abierto. */
const CANAL_CORTO = { alto: 300, holgura: 10 };
const esCanalAlto = (alto) => alto > CANAL_CORTO.alto + CANAL_CORTO.holgura;
function textoDePlegado(n, abierto) {
  /* Sin respuestas completas, «ver la respuesta» prometería una pantalla que no existe. */
  if (!CON_RESPUESTAS) return abierto ? "Ocultar" : "Ver lo que dice cada IA";
  if (abierto) return "Ocultar respuestas";
  return n === 1 ? "Ver la respuesta" : `Ver las ${n} respuestas`;
}
function botonDePlegado(dato, n) {
  const b = nodo("button", "cq-ver-resps", textoDePlegado(n, false));
  b.type = "button";
  b.setAttribute("aria-expanded", "false");
  b.onclick = () => {
    const a = dato.classList.toggle("cq-abierto");
    b.textContent = textoDePlegado(n, a);
    b.setAttribute("aria-expanded", String(a));
  };
  return b;
}
/** Una tarjeta de canal es «alta» si su contenido pasa del alto corto; se mide al
 *  verse y al cambiar de ancho. Solo el teléfono la recorta (CSS). */
function recortarCanal(c) {
  const b = nodo("button", "cq-ver-canal", "Ver todo");
  b.type = "button";
  b.setAttribute("aria-expanded", "false");
  b.onclick = () => {
    const a = c.classList.toggle("cq-abierto");
    b.textContent = a ? "Ver menos" : "Ver todo";
    b.setAttribute("aria-expanded", String(a));
  };
  c.append(b);
  const medir = () => {
    if (!c.isConnected || c.classList.contains("cq-abierto")) return;
    /* `scrollHeight` es el alto del contenido aunque esté recortado; el botón no ocupa lugar (va encima o no se ve). */
    c.classList.toggle("cq-alta", esCanalAlto(c.scrollHeight));
  };
  if (typeof ResizeObserver === "function") new ResizeObserver(medir).observe(c);
  else if (typeof requestAnimationFrame === "function") requestAnimationFrame(medir);
}

/* Ficha dato por dato: una tarjeta por dato, con lo que dice la mayoría arriba y las respuestas de cada IA
 * debajo. Un valor con varias partes separadas por «; » se muestra en lista (el texto no cambia); los largos
 * se recortan a 4 líneas con «Ver todo». */
function seccionFicha(f) {
  const fi = f.ficha_segun_ias;
  const cab = ["Ficha según las IA", "Los datos básicos que cada IA da sobre la marca, tal como los dice." + (CON_RESPUESTAS ? " Selecciona un dato para ver la respuesta de donde sale." : "")];
  if (!fi || !(fi.campos || []).length) return seccion(null, cab[0], cab[1], nodo("div", "f-sub", vacio("Las IA no dieron datos de ficha para esta marca en esta medición.")));
  const sups = [...new Set(fi.campos.flatMap((c) => Object.keys(fi.matriz[c] || {})))];
  const recortables = [];
  const textoDe = (valor) => {
    const partes = String(valor).split(/;\s+/);
    return partes.length > 1 ? nodo("span", "cq-partes", partes.map((p) => nodo("span", "cq-parte", p))) : String(valor);
  };
  const botonDeCelda = (contenido, ref, clase) => {
    const b = nodo("button", `celda-btn${clase ? ` ${clase}` : ""}`, contenido);
    b.type = "button";
    b.setAttribute("aria-haspopup", "dialog");
    b.onclick = () => abrirRespuesta(ref, b);
    return b;
  };
  const valorDe = (v) => {
    if (!(v && v.valor !== null && v.valor !== undefined)) {
      return nodo("div", "cq-valor no", CON_RESPUESTAS && v && v.response_id ? botonDeCelda("No lo dice", v, "no") : nodo("span", "muted", "No lo dice"));
    }
    const texto = nodo("span", "cq-texto cq-corta", textoDe(v.valor));
    const mas = nodo("button", "cq-mas", "Ver todo");
    mas.type = "button";
    mas.hidden = true;
    mas.onclick = () => {
      const corta = texto.classList.toggle("cq-corta");
      mas.textContent = corta ? "Ver todo" : "Ver menos";
    };
    recortables.push([texto, mas]);
    return nodo("div", "cq-valor", CON_RESPUESTAS && v.response_id ? botonDeCelda(texto, v) : texto, mas);
  };
  const tarjetas = nodo("div", "cq-datos", fi.campos.map((c) => {
    const hay = fi.consenso && fi.consenso[c] !== null && fi.consenso[c] !== undefined;
    const dato = nodo("div", "cq-dato");
    dato.append(
      nodo("div", "cq-dato-cab", nodo("h4", "cq-dato-nom", nombreDeCampo(fi, c)),
        hay ? [nodo("div", "cq-mayoria", fi.consenso[c]), fi.consenso_n && fi.consenso_n[c] ? nDeM(fi.consenso_n[c][0], fi.consenso_n[c][1]) : null]
          : nodo("div", "cq-mayoria sin", "Sin mayoría")),
      botonDePlegado(dato, sups.length),
      nodo("ul", "cq-resps", sups.map((s) => nodo("li", null, nodo("span", "ia", nomSup(s)), valorDe(fi.matriz[c] && fi.matriz[c][s])))));
    return dato;
  }));
  /* «Ver todo» solo donde el texto no cabe en 4 líneas; se mide al verse y al cambiar el ancho. */
  const revisar = () => recortables.forEach(([t, b]) => {
    if (!t.classList.contains("cq-corta")) return;
    if (!t.clientHeight) return;
    b.hidden = t.scrollHeight <= t.clientHeight + 2;
    t.classList.toggle("cq-desborda", !b.hidden);
  });
  if (typeof ResizeObserver === "function") new ResizeObserver(revisar).observe(tarjetas);
  else if (typeof requestAnimationFrame === "function") requestAnimationFrame(revisar);
  const can = fi.canales || {};
  const listaChips = (xs, vac) => (xs && xs.length ? nodo("div", "cq-chips", xs.map((x) => nodo("span", null, x))) : nodo("span", "muted", vac));
  const fila = (t, ...hijos) => nodo("div", "cq-canal-fila", nodo("div", "mini-tit", t), hijos);
  let canales = vacio("Las IA no dieron canales de contacto.");
  if (Object.keys(can).length) {
    const tarjetasDeCanal = Object.entries(can).map(([s, c]) => nodo("div", "cq-canal",
      nodo("h4", null, nomSup(s)),
      fila("Sitio", nulo(c.sitio)),
      /* Sin respuestas completas el paquete puede no traer teléfonos ni
       * correos: decir «Sin teléfonos» sería falso, así que la fila no va. */
      !CON_RESPUESTAS && !("telefonos" in c) ? null : fila("Teléfonos", listaChips(c.telefonos, "Sin teléfonos")),
      !CON_RESPUESTAS && !("correos" in c) ? null : fila("Correos", listaChips(c.correos, "Sin correos")),
      fila("Otros", c.otros && c.otros.length ? nodo("ul", null, c.otros.map((x) => nodo("li", null, x))) : nodo("span", "muted", "Sin otros canales")),
      CON_RESPUESTAS && c.response_id ? botonDeCelda("Ver la respuesta completa", c, "cq-ver") : null));
    tarjetasDeCanal.forEach(recortarCanal);
    const { fila: carril, flechas } = filaDeslizable("cq-canales", tarjetasDeCanal);
    canales = nodo("div", "cq-canales-caja", flechas, carril);
  }
  return seccion(null, cab[0], cab[1], nodo("div", "f-sub cq-ficha",
    fi.ficha_oficial_verificada ? null : nodo("p", "f-aviso", "Esta marca todavía no tiene una ficha oficial verificada, así que los datos no se comparan con nada: se muestran tal como los dicen las IA. Al verificar su ficha, la marca verá aquí qué dato es correcto y cuál no."),
    tarjetas,
    nodo("div", "mini-tit cq-canales-tit", "Canales de contacto que da cada IA"), canales));
}

/** Las secciones cualitativas, desde lo que entrega
 *  `GET /api/marca/{id}/cualitativa`: `{publica, privada?, nombres_de_superficie,
 *  nombres_de_perfil}`. Sin datos (`null`) no se muestra nada; sin la clave
 *  `privada` —un invitado— no se dibuja nada privado, ni su separador. */
function pintarCualitativa(datos) {
  if (!datos) return [];
  CUALI = { nombres_de_superficie: datos.nombres_de_superficie || {}, nombres_de_perfil: datos.nombres_de_perfil || {}, ocultos: datos.ocultos || {} };
  const out = [];
  if (datos.publica) out.push(seccionDescribe(datos.publica), seccionAtributos(datos.publica), seccionFicha(datos.publica));
  if (datos.privada) {
    out.push(conAtributo(conAtributo(nodo("div", "zona", nodo("div", "zona-txt", nodo("b", null, "Zona privada"),
      nodo("span", null, "Lo que sigue es interno y debemos definir qué uso le daremos."))), "role", "separator"), "aria-label", "Zona privada"));
    out.push(seccionEpisodios(datos.privada), seccionQuejas(datos.privada));
  }
  return out;
}

/** Cuál ficha está en pantalla: la zona cualitativa llega después de la ficha
 *  y solo se pinta si sigue siendo la misma. */
let FICHA_CUALITATIVA = 0;

/** Pide la zona cualitativa de la marca. Sin datos o con un error, la zona
 *  simplemente no se muestra: no tumba la ficha. */
async function cargarCualitativa(bid, cat) {
  try {
    return await pedir(`/api/marca/${encodeURIComponent(bid)}/cualitativa` +
      (cat ? `?categoria=${encodeURIComponent(cat)}` : ""));
  } catch (e) {
    return null;
  }
}

/* ── La ficha de un grupo ─────────────────────────────────────────────────
 *
 * El puntaje de un grupo es el promedio simple de sus marcas, una tarjeta
 * por dimensión con el reloj del grupo y una fila por marca. Los textos que
 * llevan cifras los escribe el servidor. */
function tarjetaDeDimensionDelGrupo(dim) {
  const conSignoEscala = dim.escala === "con_signo";
  const titulo = `${dim.nombre} del grupo`;
  const v = dim.puntaje.sin_dato ? null : dim.puntaje.valor;
  const texto = v === null ? "—" : (conSignoEscala ? dim.puntaje.texto : fmt(v));
  const filas = dim.marcas.map((m) => {
    const p = m.puntaje.valor;
    let barra;
    if (conSignoEscala) {
      barra = nodo("div", "pista signo-p");
      if (p !== 0 && p !== null && p !== undefined) {
        const i = nodo("i", "esc");
        enMovimiento(i, `grupo|${dim.nombre}|${m.brand_id}`, p, (n, x) => {
          const w = Math.min(Math.abs(x), 100) / 2;
          n.style.left = `${x < 0 ? MITAD - w : MITAD}%`;
          n.style.width = `${w}%`;
        }, 0);
        i.style.background = colorDe(p, true);
        barra.append(i);
      }
    } else {
      barra = nodo("div", "pista");
      const i = nodo("i", "esc");
      enMovimiento(i, `grupo|${dim.nombre}|${m.brand_id}`, Number(p) || 0, (n, x) => { n.style.width = `${Math.min(x, 100)}%`; }, 0);
      i.style.background = colorDe(p, false);
      barra.append(i);
    }
    const nom = nodo("div", "nom", boton(null, m.nombre, () => verMarca(m.brand_id)),
      conSignoEscala && m.puntaje.frase ? nodo("span", "donde", m.puntaje.frase) : null);
    return nodo("div", "gfila", logoDeFicha(m.logo, m.nombre, "sm"), nom, barra,
      nodo("span", "v", conSignoEscala ? m.puntaje.texto : fmt(p)));
  });
  return nodo("section", "card", nodo("div", "card-cab", nodo("h3", null, titulo)),
    relojDeFicha(v, conSignoEscala, titulo, texto, null),
    nodo("p", "small muted", `${dim.texto}. ${leyendaEscala(conSignoEscala)}`),
    dim.aviso ? nodo("p", "f-aviso", dim.aviso) : null,
    conSignoEscala && dim.puntaje.frase ? nodo("p", "frase", dim.puntaje.frase) : null,
    nodo("div", "grupo-filas", filas),
    conSignoEscala && dim.ayuda ? ayudaDe(dim.ayuda) : null);
}

function bloqueDeGrupo(g) {
  return seccion("Índice del grupo", "El promedio de sus marcas", null,
    nodo("div", "indice", g.dimensiones.map(tarjetaDeDimensionDelGrupo)));
}

/** La ficha de un grupo que no es una marca que se pregunte: solo el grupo. */
function pintarGrupo(d) {
  migas([{ t: "Rubros", ir: () => verGrilla(null) }, { t: d.nombre }]);
  contarVista(caminoDeMarca(d.brand_id), d.nombre, null, d.brand_id);
  const v = $("#vista");
  v.replaceChildren();
  const cont = nodo("div", "ficha");
  cont.append(nodo("div", "cab", logoDeFicha(d.logo, d.nombre, "lg"),
    nodo("div", "cab-texto", nodo("h2", null, d.nombre), nodo("div", "chips", nodo("span", "f-chip", "Grupo de marcas")))));
  cont.append(nodo("p", "f-aviso", "Las IA responden preguntas sobre las marcas del grupo, no sobre el holding. Por eso este puntaje es el promedio simple de sus marcas, y la ficha del grupo no tiene descripción, atributos ni fuentes propias."));
  cont.append(bloqueDeGrupo(d.grupo));
  v.append(cont);
  moverDesde(cont, null);
}

/* ── La respuesta completa, en un modal ───────────────────────────────────
 *
 * Una cita de «lo que dicen las IA» se abre sobre la pregunta y la
 * respuesta de donde sale, con la cita resaltada. El texto lo renderiza el
 * servidor (`markdown.py`) y es el único HTML que entra a la pantalla. */
let ORIGEN_DEL_MODAL = null;
/** La marca cuya ficha está abierta: el modal resalta SUS menciones. */
let MARCA_DE_LA_FICHA = null;
let RESPUESTA_EN_CURSO = 0;

async function abrirRespuesta(ref, desde) {
  const dlg = document.getElementById("respuesta-completa");
  if (!dlg) return;
  const mia = ++RESPUESTA_EN_CURSO;
  ORIGEN_DEL_MODAL = desde || null;
  const cuerpo = document.getElementById("resp-cuerpo");
  document.getElementById("resp-tit").textContent = "Respuesta completa";
  document.getElementById("resp-meta").replaceChildren();
  cuerpo.replaceChildren(nodo("p", "nota tenue", "Cargando…"));
  if (!dlg.open) dlg.showModal();
  let r = null;
  try {
    r = await pedir(`/api/respuesta/${encodeURIComponent(ref.response_id)}` +
      (MARCA_DE_LA_FICHA ? `?marca=${encodeURIComponent(MARCA_DE_LA_FICHA)}` : ""));
  } catch (e) {
    if (mia !== RESPUESTA_EN_CURSO) return;
    cuerpo.replaceChildren(nodo("p", "nota aviso", (e && e.codigo && e.message) || "No se pudo cargar la respuesta. Intenta de nuevo en unos minutos."));
    return;
  }
  if (mia !== RESPUESTA_EN_CURSO) return;
  pintarRespuesta(r, ref);
}

function pintarRespuesta(r, ref) {
  const cuerpo = document.getElementById("resp-cuerpo");
  document.getElementById("resp-tit").textContent = [r.marca && r.marca.nombre, r.plataforma_nombre].filter(Boolean).join(" en ") || "Respuesta completa";
  const chips = [];
  if (r.reactivo_id) chips.push(nodo("span", "f-chip", `pregunta ${r.reactivo_numero || r.reactivo_id}`));
  if (r.perfil && r.perfil.nombre) chips.push(nodo("span", "f-chip", r.perfil.nombre));
  if (r.repeticion !== null && r.repeticion !== undefined) chips.push(nodo("span", "f-chip", `repetición ${r.repeticion}`));
  if (r.con_busqueda !== null && r.con_busqueda !== undefined) chips.push(nodo("span", "f-chip", r.con_busqueda ? "con búsqueda web" : "sin búsqueda web"));
  if (r.resaltado_omitido) chips.push(conAyuda(nodo("span", "f-chip f-aviso-chip", r.resaltado_omitido.texto), r.resaltado_omitido.detalle));
  const corto = String(r.response_id || ref.response_id || "").slice(0, 10);
  chips.push(conAyuda(nodo("span", "id", `respuesta ${corto}`), "Identificador de esta respuesta en el registro de la medición."));
  const meta = document.getElementById("resp-meta");
  meta.replaceChildren(nodo("div", "f-resp-cab", chips));
  if (r.pregunta) {
    const p = nodo("p", "preg");
    /* La pregunta también pasa por el render del servidor. */
    p.innerHTML = `Se preguntó: ${r.pregunta}`;
    meta.append(p);
  }
  const txt = nodo("div", "texto-llm");
  txt.innerHTML = r.html;
  cuerpo.replaceChildren(txt);
  if (r.fuentes && r.fuentes.length) cuerpo.append(listaDeFuentes(r.fuentes));
  cuerpo.scrollTop = 0;
  const marca = txt.querySelector ? txt.querySelector("mark.mencion") : null;
  if (marca) {
    const arriba = marca.getBoundingClientRect().top - cuerpo.getBoundingClientRect().top;
    cuerpo.scrollTop = Math.max(0, arriba - cuerpo.clientHeight / 3);
  }
  document.getElementById("resp-cerrar").focus();
}

/** Los comportamientos de la ficha que dependen del documento entero: el
 *  modal y el globo de ayuda. Se montan una vez, al arrancar el panel. */
function montarFicha() {
  document.addEventListener("tema-panel", cruzarTema);
  const dlg = document.getElementById("respuesta-completa");
  if (dlg) {
    dlg.addEventListener("close", () => {
      RESPUESTA_EN_CURSO += 1;
      const o = ORIGEN_DEL_MODAL;
      ORIGEN_DEL_MODAL = null;
      if (o && document.contains(o)) o.focus();
    });
    document.getElementById("resp-cerrar").addEventListener("click", () => dlg.close());
    dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });
  }
  const elegir = document.getElementById("elegir-marca");
  if (elegir) {
    /* Cerrar con Escape o con el botón es «no elegir nada». */
    elegir.addEventListener("close", () => { if (ELECCION) cerrarEleccion(null); });
    document.getElementById("elegir-cerrar").addEventListener("click", () => cerrarEleccion(null));
    elegir.addEventListener("click", (e) => { if (e.target === elegir) cerrarEleccion(null); });
  }
  const globo = document.getElementById("globo");
  if (!globo) return;
  document.addEventListener("pointerover", (e) => {
    const t = e.target.closest ? e.target.closest("[data-tip]") : null;
    if (!t) { globo.hidden = true; return; }
    globo.textContent = t.dataset.tip;
    globo.hidden = false;
    /* Con toque no hay movimiento previo: se coloca ya en el punto tocado. */
    if (ES_TOQUE(e)) colocar(e);
  });
  const colocar = (e) => {
    const x = Math.min(e.clientX + 12, window.innerWidth - globo.offsetWidth - 8);
    globo.style.left = `${Math.max(8, x)}px`;
    globo.style.top = `${e.clientY + SEPARACION_GLOBO}px`;
  };
  document.addEventListener("pointermove", (e) => { if (!globo.hidden) colocar(e); });
  document.addEventListener("pointerleave", () => { globo.hidden = true; });
}

/* ── La ficha de marca ──
 *
 * `comp`: lo que la dirección pide comparar, `{vs, cartera}`. Si la ficha en
 * pantalla ya es la de esta marca y categoría (Atrás y Adelante entre dos
 * comparaciones), solo se repinta la comparación. */
async function verMarca(bid, cat = null, comp = {}) {
  const pedido = { vs: comp.vs || null, cartera: comp.vs ? (comp.cartera || []) : [] };
  publicar({ vista: "marca", categoria: cat, brand_id: bid, plataforma: null, vs: pedido.vs, cartera: pedido.cartera });
  MARCA_DE_LA_FICHA = bid;
  const v = $("#vista");
  if (FICHA && FICHA.bid === bid && FICHA.cat === cat && v.contains && v.contains(FICHA.nodos.raiz)) {
    return cambiarComparacion(FICHA, pedido);
  }
  PEDIDOS.clear();
  const yo = ++FICHA_EN_PANTALLA;
  FICHA = null;
  v.replaceChildren(el("p", "cargando", "Cargando…"));
  const d = await pedirUnaVez(`/api/marca/${encodeURIComponent(bid)}` + (cat ? `?categoria=${encodeURIComponent(cat)}` : ""));
  /* Una marca que ninguna respuesta nombró no tiene ficha: el enlace lleva a la lista de su rubro. */
  if (d.redirigir_a) {
    if (yo !== FICHA_EN_PANTALLA) return;
    return verCategoria(d.redirigir_a.categoria);
  }
  /* Un grupo sin categoría propia: ni posición, ni promedio de categoría, ni araña. */
  if (d.solo_grupo) {
    /* La ficha de un grupo no trae su propio «volver»: se usa el de la cabecera. */
    const vc = document.getElementById("volver-rubros");
    if (vc) vc.hidden = false;
    return pintarGrupo(d);
  }
  /* El nombre de la dimensión lo pone el servidor (`nombres_de_dimension`, de
   * su mapa de dimensiones): un nombre escrito aquí es una copia del mapa. */
  const raiz = nodo("div", "ficha");
  const hueco = () => nodo("div", "hueco");
  const E = { bid, cat, d, f: datosDeFicha(d), vs: null, cartera: null,
    nodos: { raiz, ancla: nodo("div", "cg-ancla"), cab: hueco(), cartera: hueco(), indice: hueco(), fuentes: hueco() } };
  await cargarComparacion(E, pedido);
  if (yo !== FICHA_EN_PANTALLA) return;
  FICHA = E;
  migas([
    { t: "Rubros", ir: () => verGrilla(null) },
    { t: d.categoria.nombre, ir: () => verCategoria(d.category_id) },
    { t: d.nombre },
  ]);
  contarVista(caminoDeMarca(bid), `${d.nombre} · ${d.categoria.nombre}`, d.category_id, bid);
  raiz.append(E.nodos.ancla, E.nodos.cab, E.nodos.cartera, E.nodos.indice, E.nodos.fuentes);
  const arriba = el("div", "cg cg-volver-ficha");
  const volver = el("button", "cg-ver cg-des-volver");
  volver.type = "button";
  volver.append(el("span", "cg-ver-flecha", "←"), el("span", null, "Volver al rubro"));
  volver.setAttribute("aria-label", `Volver a ${d.categoria.nombre}`);
  volver.onclick = () => verCategoria(d.category_id);
  arriba.append(volver);
  if (d.logo) {
    arriba.classList.add("con-logo");
    arriba.append(nodo("div", "cg-logo-flota", logoDeFicha(d.logo, d.nombre, "lg")));
  }
  const nombreFlota = nodo("div", "cg-nombre-flota", nodo("span", null, d.nombre));
  nombreFlota.setAttribute("aria-hidden", "true");
  arriba.append(nombreFlota);
  v.replaceChildren(arriba, raiz);
  pintarFichaComparada(E);
  /* La entrada de los medidores: solo la primera vez que se pinta la ficha;
   * al comparar, la ficha ya mueve sus propios cambios. */
  vigilarEntradaDeMedidores(raiz);
  const miFicha = ++FICHA_CUALITATIVA;
  /* La zona cualitativa es SOLO la de la marca de la ficha: la comparación no
   * pide nunca la de otra marca (tiene una zona privada). */
  const datos = await cargarCualitativa(bid, d.category_id);
  if (miFicha !== FICHA_CUALITATIVA) return;
  const zonas = pintarCualitativa(datos);
  /* La entrada a las respuestas completas cierra la zona pública: va justo
   * antes del separador de la zona privada, o al final si no lo hay. */
  if (CON_RESPUESTAS && typeof entradaARespuestas === "function") {
    const privada = zonas.findIndex((x) => x.classList && x.classList.contains("zona"));
    zonas.splice(privada < 0 ? zonas.length : privada, 0, entradaARespuestas(d.nombre, bid, cat));
  }
  /* La zona cualitativa es solo de la marca: llega oculta si ya se compara. */
  zonas.forEach((x) => {
    soloDeLaMarca(x);
    if (E.vs || E.cartera) x.hidden = true;
    raiz.append(x);
  });
  /* Las filas deslizables de la zona cualitativa llevan la misma pista «desliza ›» del índice en el teléfono. */
  if (window.Rubros && window.Rubros.pistaDesliza) raiz.querySelectorAll(".cq-fila").forEach((f) => window.Rubros.pistaDesliza(f));
}

function bloqueSuperficie(s, marca) {
  const n = el("div", "superficie");
  const cab = el("div", "sup-cabecera");
  /* El NOMBRE de producto, no el identificador de la tabla. Lo resuelve el
   * servidor en `vocabulario.py`, que es el único sitio del panel donde un
   * identificador se vuelve nombre; si una plataforma entrara sin nombre
   * declarado, lo que llega acá es su identificador y no un hueco. */
  cab.append(el("span", "sup-nombre", s.nombre || s.plataforma));

  /* Las pastillas, con un hueco entre las de cada reactivo cuando la
   * apertura está disponible: así se ve de un vistazo que un 3 de 6 puede
   * ser «3 y 0» y no «uno sí, uno no».
   *
   * **Cuántos reactivos hay sale del dato**, no de un `=== 2`: ese número
   * era 2 y hoy es 1, y con la comparación fija la ficha se habría caído a
   * la rama de abajo —sin separadores y sin el `title` por reactivo— sin
   * que nada se pusiera rojo. Con un solo reactivo no hay separador que
   * dibujar, que es lo correcto, y el `title` sigue estando. */
  const pas = el("div", "pastillas");
  const porR = s.por_reactivo || [];
  if (porR.length) {
    porR.forEach((r, ri) => {
      for (let k = 0; k < r.respuestas; k++) {
        const p = el("div", `pastilla${k < r.apariciones ? " llena" : ""}${ri && !k ? " sep" : ""}`);
        p.title = `Pregunta ${r.numero || r.reactivo_id}: ${r.apariciones} de ${r.respuestas}`;
        pas.append(p);
      }
    });
  } else {
    for (let k = 0; k < s.respuestas; k++)
      pas.append(el("div", `pastilla${k < s.apariciones ? " llena" : ""}`));
  }
  cab.append(pas);
  cab.append(el("span", "nota", `${s.apariciones} de ${s.respuestas}`));

  /* `peso 30,9% · decidido` decía lo contrario de lo que quería decir:
   * «decidido» se lee como *confirmado*, y lo que el campo declara es que
   * ese número NO se midió. El texto y su explicación los escribe el
   * servidor —llevan la cifra adentro— y acá solo se elige el tono. */
  const peso = el("span", "chip", s.peso_texto);
  if (s.peso_es_juicio) peso.classList.add("aviso");
  peso.title = s.peso_detalle;
  cab.append(peso);

  if (s.prominencia_no_aplica) {
    const c = el("span", "chip", "no apareció");
    c.title =
      `Ninguna de las ${s.respuestas} respuestas de esta superficie la nombró. ` +
      `Es un cero medido, no un dato faltante.`;
    cab.append(c);
  }
  n.append(cab);

  if (porR.length) {
    const pr = el("div", "por-reactivo");
    porR.forEach((r) => {
      const x = el("span");
      x.append(el("span", null, `pregunta ${r.numero || r.reactivo_id}: `));
      x.append(el("b", null, `${r.apariciones}/${r.respuestas}`));
      pr.append(x);
    });
    /* La aclaración que impide la lectura falsa del 50 %. El texto y su
     * explicación los deriva el servidor: llevan el conteo de reactivos
     * adentro, y acá decían «las dos preguntas» en una rama que con un solo
     * reactivo ya no se dibuja. */
    if (s.concentrada_en_un_reactivo && s.texto_concentrada) {
      const av = el("span", "chip aviso", s.texto_concentrada);
      av.title = s.detalle_concentrada;
      pr.append(av);
    }
    n.append(pr);
  }

  if (!CON_RESPUESTAS) return n;
  const dr = el("div", "celdas-drill");
  const b = el("button", null,
    `Ver las ${s.respuestas} respuestas de ${s.nombre || s.plataforma} →`);
  /* La categoría solo viaja si la marca está en varias (ver `verMarca`). */
  const enVarias = !!(marca.categorias_de_la_marca &&
                      marca.categorias_de_la_marca.length);
  b.onclick = () => verCelda(marca.brand_id, s.plataforma, marca,
                             enVarias ? marca.category_id : null);
  dr.append(b);
  n.append(dr);
  return n;
}

/* ── La araña por superficie ──────────────────────────────────────────────
 *
 * El encargo del equipo: «En la ficha por marca, incorporemos gráficos de araña
 * para poder ver el puntaje que logra la marca por superficie. Pon como
 * segunda serie más tenue detrás el puntaje logrado por la marca líder de
 * la categoría.»
 *
 * **Se dibuja a mano, sin librería.** Este front es estático y sin build y
 * hoy carga exactamente dos scripts de afuera, los de Firebase. Una araña
 * de seis ejes son unas decenas de líneas de SVG; meter una librería de
 * gráficos por CDN agregaría superficie externa a un panel que se despliega
 * con nombres de clientes reales.
 *
 * **Tres decisiones del equipo, que acá no se revisitan.** Los ejes van
 * EQUIESPACIADOS y el peso de la superficie no se menciona —ni en el rótulo
 * del eje ni en una nota al pie—; cuando la marca encabeza su categoría la
 * serie de atrás es la segunda; y la serie de atrás lleva SIEMPRE el nombre
 * de la marca que es, nunca «la líder» en abstracto.
 *
 * **Qué escribe quién.** La geometría es de este archivo; los nombres y las
 * frases, no: los nombres de plataforma salen de `vocabulario.py` por el
 * payload, y las frases con cifras adentro —la marca que no apareció en
 * ninguna superficie, la categoría sin segunda marca, quién es la serie de
 * atrás— las deriva `vistas.arana`.
 *
 * **Lo que se ve y lo que se lee son dos cosas.** La araña dice la FORMA de
 * un perfil de un vistazo y no sirve para leer un valor: nadie saca una
 * cifra de un vértice. Por eso debajo va la tabla con las dos series, que
 * además es lo único que un lector de pantalla puede recorrer y lo que
 * queda en pie cuando la pantalla es angosta y los rótulos no entran.
 *
 * **Las dos series no se distinguen sólo por opacidad.** Difieren en tono,
 * en trazo —continuo contra discontinuo— y en la forma del vértice
 * —redondo contra cuadrado—. Quien no distingue bien los colores las separa
 * igual, y en una impresión en blanco y negro también.
 */

/* El namespace de SVG. `createElementNS` lo exige: un `<svg>` creado con
 * `createElement` queda en el namespace de HTML y el navegador lo trata
 * como un elemento desconocido — no pinta nada y tampoco da error. */
const SVG = "http://www.w3.org/2000/svg";

/* La geometría, en unidades del `viewBox` y no en píxeles: el SVG escala
 * entero con el ancho disponible, así que esto son proporciones. Lo que
 * sobra alrededor del radio es el sitio de los rótulos de los ejes, y por
 * eso el lienzo NO es cuadrado: a los lados hay que dejar el ancho del
 * nombre de plataforma más largo, y arriba y abajo sólo la altura de una
 * línea. Con un lienzo cuadrado esa diferencia quedaba como aire muerto
 * adentro de la tarjeta y el gráfico se veía más chico de lo que es.
 *
 * (El nombre no se escribe acá ni como ejemplo: los nombres de plataforma
 * viven en `vocabulario.py` y en ningún otro sitio del panel, y hay un
 * test que lee ESTE archivo entero —comentarios incluidos— para que una
 * segunda tabla no pueda esconderse en una explicación.) */
const ARANA = { ancho: 560, alto: 420, centroX: 280, centroY: 210, radio: 150,
                anillos: 4, vertice: 7, separacion: 16, muestra: 24 };

function svgEl(tag, attrs, clase, texto) {
  const n = document.createElementNS(SVG, tag);
  if (clase) n.setAttribute("class", clase);
  for (const k in attrs || {}) n.setAttribute(k, attrs[k]);
  if (texto !== undefined && texto !== null) n.textContent = String(texto);
  return n;
}

/** El punto del eje `i` de `n`, a la fracción `f` del radio.
 *
 *  Primer eje ARRIBA y después en el sentido del reloj. `f` va de 0 —el
 *  centro exacto— a 1 —el anillo de afuera—, que es la propiedad que el
 *  test mide contra el payload: un 100 llega al borde y un 0 al centro. */
function puntoDeArana(i, n, f) {
  const ang = -Math.PI / 2 + (i * 2 * Math.PI) / n;
  const r = ARANA.radio * Math.max(0, Math.min(1, f));
  return { x: ARANA.centroX + r * Math.cos(ang), y: ARANA.centroY + r * Math.sin(ang), ang };
}

/** Los vértices de una serie de valores, en el orden de los ejes, sobre una
 *  escala que llega hasta `max` (100 salvo que el radar la haya ajustado). */
const verticesDeArana = (valores, max = 100) => valores.map((v, i) =>
  puntoDeArana(i, valores.length, (v === null || v === undefined ? 0 : v) / max));

/** Hasta dónde llega el eje: el menor valor redondo que cubra el máximo de
 *  las series con un 10 % de holgura. Una marca en cero en todas partes no
 *  tiene nada que agrandar y se queda en la escala completa. */
const ESCALAS_DEL_RADAR = [10, 20, 25, 50, 100];
/** Los valores que rotulan los anillos de cada escala. */
const ANILLOS_DEL_RADAR = {
  10: [2, 4, 6, 8, 10], 20: [5, 10, 15, 20], 25: [5, 10, 15, 20, 25],
  50: [10, 20, 30, 40, 50], 100: [25, 50, 75, 100],
};
function escalaDelRadar(series) {
  const vals = series.flat().filter((v) => v !== null && v !== undefined);
  const m = vals.length ? Math.max(...vals) : 0;
  if (m <= 0) return 100;
  return ESCALAS_DEL_RADAR.find((c) => c >= m * 1.1) || 100;
}

const puntosDeArana = (vs) => vs.map((p) => `${p.x},${p.y}`).join(" ");

/** La reja: los anillos de fondo y un radio por eje.
 *
 *  El anillo de afuera es el tope de la escala y va marcado distinto: sin
 *  él, «llegar al borde» no tendría borde contra el cual leerse. */
function rejaDeArana(n, escala = 100) {
  const g = svgEl("g", null, "arana-reja");
  const anillos = ANILLOS_DEL_RADAR[escala];
  anillos.forEach((valor, k) => {
    g.append(svgEl("polygon",
      { points: puntosDeArana(verticesDeArana(new Array(n).fill(valor), escala)) },
      k === anillos.length - 1 ? "arana-anillo arana-borde" : "arana-anillo"));
    /* El valor real de cada anillo, en el medio del lado entre el primer eje y
     * el segundo: sobre un eje taparía el rótulo de la plataforma. */
    const medio = -Math.PI / 2 + Math.PI / n, rr = (ARANA.radio * valor / escala) * Math.cos(Math.PI / n);
    g.append(svgEl("text", {
      x: ARANA.centroX + rr * Math.cos(medio), y: ARANA.centroY + rr * Math.sin(medio),
      "text-anchor": "middle", "dominant-baseline": "middle",
    }, "arana-anillo-v", fmt(valor, 0)));
  });
  verticesDeArana(new Array(n).fill(escala), escala).forEach((p) => {
    g.append(svgEl("line",
      { x1: ARANA.centroX, y1: ARANA.centroY, x2: p.x, y2: p.y }, "arana-radio"));
  });
  return g;
}

/** Una serie: el polígono y un vértice marcado por eje.
 *
 *  Los vértices se dibujan SIEMPRE, y por eso la marca que está en cero en
 *  todas sus superficies no desaparece: su polígono tiene área cero, pero
 *  los vértices caen uno encima del otro y lo que queda en el centro es un
 *  punto, no un gráfico vacío. */
function serieDeArana(valores, clase, cuadrado, titulos, escala = 100) {
  const g = svgEl("g", null, `arana-serie ${clase}`);
  const area = svgEl("polygon", null, "arana-area");
  g.append(area);
  const vertices = valores.map((_, i) => {
    const t = (titulos || [])[i];
    const v = cuadrado
      ? svgEl("rect", { width: ARANA.vertice, height: ARANA.vertice }, "arana-vertice")
      : svgEl("circle", { r: ARANA.vertice / 2 }, t ? "arana-vertice arana-vertice-hueco" : "arana-vertice");
    if (t) v.append(svgEl("title", null, null, t));
    g.append(v);
    return v;
  });
  /* Se mueve en fracciones del radio, no en valores: si la escala cambia
   * (una serie nueva más alta), la serie va de donde se veía a donde va. */
  const fracciones = valores.map((v) => (v === null || v === undefined ? 0 : v) / escala);
  enMovimiento(g, `radar|${clase}`, fracciones, (_, fs) => {
    const vs = fs.map((f, i) => puntoDeArana(i, fs.length, f));
    area.setAttribute("points", puntosDeArana(vs));
    vs.forEach((p, i) => {
      if (cuadrado) {
        vertices[i].setAttribute("x", p.x - ARANA.vertice / 2);
        vertices[i].setAttribute("y", p.y - ARANA.vertice / 2);
      } else {
        vertices[i].setAttribute("cx", p.x);
        vertices[i].setAttribute("cy", p.y);
      }
    });
  }, fracciones.map(() => 0));
  return g;
}

/** Las series del radar, en un único punto de pintura. **El orden es la
 *  propiedad que falla en silencio:** en SVG pinta primero lo que está
 *  primero, así que la referencia va antes, la marca comparada después y la
 *  marca de la ficha al final, encima de todas. */
function pintarSeriesDelRadar(svg, series, escala) {
  series.filter(Boolean).forEach((x) =>
    svg.append(serieDeArana(x.valores, x.clase, x.cuadrado, x.titulos || null, escala)));
}

/** Los rótulos de los ejes: el nombre, y el ordinal que lo reemplaza
 *  cuando la pantalla es angosta.
 *
 *  Los dos se dibujan siempre y el CSS elige cuál se ve. En una pantalla
 *  angosta el nombre no entra —el SVG escala entero, así que achicarlo
 *  achica también la letra— y lo que queda es el ordinal, que apunta a la
 *  fila con el mismo ordinal en la tabla de abajo. Degrada a una lectura
 *  completa, no a un recorte. */
function rotulosDeArana(ejes) {
  const g = svgEl("g", null, "arana-ejes");
  ejes.forEach((e, i) => {
    const p = puntoDeArana(i, ejes.length, 1);
    const cos = Math.cos(p.ang), sen = Math.sin(p.ang);
    const sitio = {
      x: p.x + cos * ARANA.separacion,
      y: p.y + sen * ARANA.separacion,
      "text-anchor": Math.abs(cos) < 0.2 ? "middle" : (cos > 0 ? "start" : "end"),
    };
    g.append(svgEl("text", sitio, "arana-nombre", e.nombre));
    g.append(svgEl("text", sitio, "arana-ordinal", i + 1));
  });
  return g;
}

/** La muestra de una serie en la leyenda: la MISMA forma que en el gráfico.
 *
 *  Es un SVG diminuto y no un cuadrito de color a propósito: las dos series
 *  se distinguen por el trazo y por la forma del vértice, no sólo por el
 *  tono, así que la muestra tiene que llevarlos o no muestra nada. */
function muestraDeArana(clase, cuadrado) {
  /* El doble de ancho que de alto: con un cuadrado, el vértice tapaba el
   * único hueco del punteado y la línea se veía continua. */
  const m = ARANA.muestra, L = 2 * m;
  const s = svgEl("svg", { viewBox: `0 0 ${L} ${m}` },
    `arana-muestra arana-serie ${clase}`);
  s.append(svgEl("line", { x1: 0, y1: m / 2, x2: L, y2: m / 2 }, "arana-area"));
  s.append(cuadrado
    ? svgEl("rect", { x: L / 2 - m / 8, y: m / 2 - m / 8, width: m / 4, height: m / 4 },
        "arana-vertice")
    : svgEl("circle", { cx: L / 2, cy: m / 2, r: m / 8 }, "arana-vertice"));
  return s;
}

/** La tabla de las dos series: lo que la araña NO sabe decir.
 *
 *  Un vértice no se lee como cifra, un lector de pantalla no recorre un
 *  polígono, y en una pantalla angosta los rótulos de los ejes no entran.
 *  Las tres cosas las resuelve la misma tabla, así que es parte del
 *  gráfico y no un apéndice. El ordinal de la primera columna es el que el
 *  SVG dibuja en la punta de cada eje. */
/** El mayor de la fila va en negrita (`gana`); con empate arriba, ninguno. Se
 *  compara a un decimal, como se muestran las cifras. `pares`: `[celda, valor]`. */
function marcarMayorDeLaFila(pares) {
  const cifras = pares.filter(([c, v]) => c && v !== null && v !== undefined && isFinite(v))
    .map(([celda, v]) => ({ celda, r: Math.round(v * 10) }));
  if (cifras.length < 2) return;
  const max = Math.max(...cifras.map((x) => x.r));
  const arriba = cifras.filter((x) => x.r === max);
  if (arriba.length === 1) arriba[0].celda.classList.add("gana");
}
function tablaDeArana(ejes, d, detras, comparada) {
  const t = el("table", "arana-tabla");
  const cab = el("tr");
  cab.append(el("th", "arana-ord", "#"));
  cab.append(el("th", null, "Superficie"));
  cab.append(el("th", "arana-val", d.nombre));
  if (comparada) cab.append(el("th", "arana-val comparada", comparada.nombre));
  if (detras) cab.append(el("th", "arana-val tenue", detras.nombre));
  const cabecera = el("thead");
  cabecera.append(cab);
  t.append(cabecera);
  const cuerpo = el("tbody");
  ejes.forEach((e, i) => {
    const fila = el("tr");
    fila.append(el("td", "arana-ord", i + 1));
    fila.append(el("td", null, e.nombre));
    const propia = el("td", "arana-val", num(e.valor));
    if (e.noAparecio) {
      propia.classList.add("cero-medido");
      propia.title = "No apareció en ninguna respuesta de esta superficie.";
    }
    fila.append(propia);
    const pares = [[propia, e.valor]];
    if (comparada) {
      const v = comparada.superficies[i].puntaje, c = el("td", "arana-val comparada", num(v));
      fila.append(c); pares.push([c, v]);
    }
    if (detras) {
      const otra = detras.superficies[i], c = el("td", "arana-val tenue", num(otra ? otra.puntaje : null));
      fila.append(c); pares.push([c, otra ? otra.puntaje : null]);
    }
    marcarMayorDeLaFila(pares);
    cuerpo.append(fila);
  });
  t.append(cuerpo);
  return t;
}

/* ── Vista 4 · El drill-down ────────────────────────────────────────────── */

async function verCelda(bid, plataforma, marca, cat = null) {
  publicar({ vista: "celda", categoria: cat, brand_id: bid, plataforma });
  const v = $("#vista");
  v.replaceChildren(el("p", "cargando", "Cargando las respuestas…"));
  const d = await pedir(
    `/api/marca/${encodeURIComponent(bid)}/superficie/${encodeURIComponent(plataforma)}` +
    (cat ? `?categoria=${encodeURIComponent(cat)}` : ""));
  /* Esta es la pantalla más profunda, y su miga de pan es el único camino
   * de salida. Perdía la categoría, así que desde la evidencia cruda no se
   * podía volver a ella: había que retroceder a la ficha de marca y pinchar
   * de nuevo.
   *
   * La categoría sale del PAYLOAD y no de `marca`, que es el tercer
   * argumento y es opcional: `verCelda` se llama hoy desde un solo sitio
   * que sí lo pasa, pero el camino de vuelta de la pantalla más profunda no
   * puede depender de que el próximo sitio se acuerde. */
  const cid = d.category_id;
  /* Los dos nombres legibles salen del PAYLOAD, no de los argumentos: lo
   * que llega acá —`bid`, `plataforma`— son los identificadores de la URL. */
  const nombreCat = (d.categoria && d.categoria.nombre) || cid;
  const nombrePlat = d.plataforma_nombre || plataforma;
  migas([
    { t: "Rubros", ir: () => verGrilla(null) },
    ...(cid ? [{ t: nombreCat, ir: () => verCategoria(cid) }] : []),
    { t: d.nombre, ir: () => verMarca(bid, cat) },
    { t: nombrePlat },
  ]);
  contarVista(caminoDeMarca(bid, `/superficie/${encodeURIComponent(plataforma)}`),
    [d.nombre, cid ? nombreCat : null, nombrePlat].filter(Boolean).join(" · "), cid || null, bid);
  v.replaceChildren();

  const t = el("section", "tarjeta");
  const h = el("header");
  const c = el("div");
  c.append(el("h2", null, `${d.nombre} en ${nombrePlat}`));
  const aparece = d.respuestas.filter((r) => r.aparece).length;
  const sinNombrar = d.respuestas.length - aparece;
  /* Se listan TODAS las respuestas, también aquellas donde la marca no
   * aparece. Sin eso, un cero medido hay que creérselo; con eso se audita.
   *
   * La frase se arma acá —y no en el servidor como el resto— porque cuenta
   * lo que quedó EN PANTALLA, que es la misma excepción declarada para los
   * dos avisos del ranking. Y la concordancia sale del conteo: decía «Las
   * otras 1 también están aquí». */
  c.append(el("p", "sub",
    `${plural(d.respuestas.length, "respuesta", "respuestas")}. ` +
    `La nombran en ${aparece}. ` +
    (sinNombrar === 0
      ? "Todas la nombran."
      : (sinNombrar === 1
          ? "La otra también está aquí"
          : `Las otras ${sinNombrar} también están aquí`) +
        ", con su texto: un cero medido se audita, no se cree.")));
  h.append(c);
  t.append(h);

  d.respuestas.forEach((r) => {
    const n = el("div", "respuesta");
    const cab = el("div", "resp-cabecera");
    cab.append(el("span", "chip", `pregunta ${r.reactivo_numero || r.reactivo_id}`));
    cab.append(el("span", "chip", `repetición ${r.run_index}`));
    if (r.web_search) cab.append(el("span", "chip", "con búsqueda web"));
    if (r.aparece) {
      r.menciones.forEach((m) => {
        const x = el("span", "chip empate", `posición ${m.orden}`);
        x.title =
          `«${m.mencion}» en el carácter ${m.pos_char}, ${m.veces} vez/veces en la ` +
          `respuesta. El orden sale de esa posición, no de que el modelo haya ` +
          `numerado una lista.`;
        cab.append(x);
        /* El riesgo de coincidencia, ya traducido por el servidor. El campo
         * de origen se llama `confianza` pero lleva `riesgo_matching`: un
         * `alto` es riesgo alto, o sea confianza baja. Acá solo se muestra
         * cuando hay algo que advertir. */
        const rg = m.riesgo_de_coincidencia;
        if (rg && rg.texto) {
          const w = el("span", "chip aviso", rg.texto);
          w.title = rg.detalle;
          cab.append(w);
        }
      });
    } else {
      const x = el("span", "chip", "no la nombra");
      x.title = "Esta respuesta existe y no menciona a la marca. Es parte del cero medido.";
      cab.append(x);
    }
    /* Menciones que quedaron SIN resaltar. No es la pastilla anterior con
     * otro texto: antes había un resaltado dudoso en pantalla y el chip lo
     * declaraba («resaltado incierto»); ahora no hay resaltado, y lo que se
     * declara es su ausencia — llamarla «incierta» describiría lo que había
     * antes.
     *
     * El rótulo y el detalle vienen DERIVADOS del servidor
     * (`vistas.resaltado_omitido`): la cuenta y los nombres salen de las
     * menciones que de verdad se omitieron. Cuando no se omite ninguna el
     * servidor manda `null` y acá no se dibuja nada, que es la misma regla
     * del resto del panel — una frase que afirma algo del dato o es
     * correcta o desaparece. */
    if (r.resaltado_omitido) {
      const x = el("span", "chip aviso", r.resaltado_omitido.texto);
      x.title = r.resaltado_omitido.detalle;
      cab.append(x);
    }
    /* El identificador de la respuesta, con su rótulo. Suelto, en la fila
     * de pastillas, se leía como un código de error. El rótulo es una
     * palabra fija y no una frase derivada: nombra un campo, no explica
     * una cifra, así que no puede envejecer. */
    const corto = r.response_id.slice(0, 10);
    const ident = el("span", "id", `respuesta ${corto}`);
    ident.title =
      "Identificador de esta respuesta en el registro de la corrida. Sirve " +
      "para volver a pedirla por su nombre.";
    cab.append(ident);
    n.append(cab);

    if (r.prompt) {
      const p = el("p", "nota tenue");
      p.style.marginBottom = "9px";
      /* El prompt también pasa por el render del servidor: las plantillas
       * traen negritas y no se muestran con los asteriscos a la vista. */
      p.innerHTML = `Se preguntó: ${r.prompt}`;
      n.append(p);
    }

    const txt = el("div", `texto-llm${r.aparece ? " aparece" : ""}`);
    /* ÚNICO innerHTML con contenido del servidor en este archivo. El HTML
     * lo produce `markdown.py`, que escapa todo lo que viene del modelo y
     * emite solo las etiquetas de su propio subconjunto. */
    txt.innerHTML = r.html;
    n.append(txt);

    if (r.fuentes.length) n.append(listaDeFuentes(r.fuentes));
    t.append(n);
  });
  v.append(t);
}

/** La lista de fuentes citadas de una respuesta.
 *
 * Sale de `verCelda` —que es `async` y pide datos— para que el arnés del
 * front pueda EJECUTARLA, que es la única forma de comprobar que una fuente
 * sin resolver no se dibuja como enlace. Leer el JS no lo distingue: con el
 * defecto puesto y sin él, el archivo tiene un `el("a", …)`.
 */
function listaDeFuentes(fuentes) {
  const f = el("div", "fuentes");
  f.append(el("div", null, `${fuentes.length} fuentes citadas:`));
  const ul = el("ul");
  fuentes.slice(0, 6).forEach((s) => {
    const li = el("li");
    /* El enlace apunta a `url`, que el servidor saca de `url_final` de la
     * vista de fuentes. Gemini no cita la URL de su fuente sino un
     * redirector efímero, así que pintar lo que venía del proveedor era
     * pintar un link muerto — y el redirector ya no llega hasta acá.
     *
     * Cuando no hay destino, `url` viene nulo a propósito y NO se cae a
     * nada: se dibuja como texto con su etiqueta. Un enlace roto con cara
     * de enlace bueno es peor que uno que declara que no se puede abrir.
     * La fuente igual se muestra — que el modelo la haya citado es un
     * hecho, se pueda abrir o no. */
    const texto = el("span", s.etiqueta_es_dominio ? "dominio" : null, s.etiqueta);
    /* Solo http(s): el servidor ya lo exige (`vistas.fuente`), y esta es la
     * segunda llave. Cualquier otro esquema (`javascript:`, `data:`) se
     * dibuja como texto, igual que una fuente sin destino. */
    if (typeof s.url === "string" && /^https?:\/\//i.test(s.url)) {
      const a = el("a");
      a.href = s.url; a.target = "_blank"; a.rel = "noopener noreferrer";
      a.append(texto);
      li.append(a);
    } else {
      li.append(texto);
    }
    /* El estado solo se dibuja cuando hay algo que decir. `no_requeria` es
     * el 84 % de las fuentes —las cinco superficies cuyas URLs ya son
     * finales— y etiquetarlas marcaría el caso normal como novedad. */
    if (s.etiqueta_resolucion) {
      const nota = el("span", "resolucion", s.etiqueta_resolucion);
      nota.dataset.resolucion = s.resolucion;
      li.append(" ", nota);
    }
    ul.append(li);
  });
  f.append(ul);
  return f;
}

/* ── Opinar: el botón flotante del piloto ─────────────────────────────────
 *
 * Los invitados del piloto miran textos, clasificaciones y cifras que nadie
 * fuera del equipo había mirado. Lo que faltaba era el camino de vuelta: un
 * lugar donde decir «esta frase no se entiende», «esta marca no es de esta
 * categoría», «este número está mal», sin salirse de la pantalla en la que
 * están.
 *
 * **La cita sale de lo que tengan seleccionado.** Es lo que resuelve
 * «opinar de los textos» sin construir anclaje de elementos: si hay una
 * selección al abrir, el formulario la cita, y entonces cada comentario
 * dice solo de qué frase habla. La selección se captura en `pointerdown` y
 * no en `click` a propósito: al apretar el botón el navegador ya movió el
 * foco y la selección puede haberse ido.
 *
 * **La dirección NO se reconstruye acá.** Sale de `rutaAHash(ruta)`, que es
 * el único traductor de estado a URL de este archivo. Un segundo sitio que
 * arme direcciones es un sitio que se queda atrás en cuanto entre la quinta
 * vista.
 *
 * **Lo que este formulario manda es todo lo que manda.** Tipo, comentario,
 * cita, dirección, viewport y user-agent. Quién escribe, de qué corrida son
 * las cifras y de qué marca habla la pantalla los deriva el SERVIDOR: si el
 * navegador pudiera declararlos, un comentario quedaría archivado contra
 * una medición que nadie vio. Ver `segunlaia/api/panel/feedback.py`.
 *
 * **El pantallazo nunca bloquea el envío.** Es un clic aparte, explícito,
 * con vista previa y con un botón para descartarlo; si el navegador no sabe
 * capturar, si la persona cancela el diálogo o si la foto no se puede
 * armar, el comentario se manda igual y se dice por qué no va la imagen.
 */

/* Las cuatro opciones de «¿Sobre qué es?». El VALOR es el contrato con el
 * servidor (C13) y no cambia; lo que se ve —título y bajada— es solo
 * pantalla. Se dibujan como tarjetas sobre radios de verdad: el radio sigue
 * ahí (oculto a la vista, no al lector de pantalla ni al teclado), así que
 * las flechas eligen como siempre y el envío lee `:checked` como siempre. */
const TIPOS_DE_OPINION = [
  ["texto", "Un texto", "Una frase que no dice lo que debería o que no se entiende bien."],
  ["clasificacion", "Una clasificación", "Una marca o una fuente que crees que quedó en el lugar equivocado."],
  ["dato", "Un dato", "Una cifra o un hecho que crees que no cuadra."],
  ["otro", "Otra cosa", "Una idea, una duda o lo que no encaje en lo anterior."],
];

/* Los textos fijos del formulario, juntos, para leerlos de una vez. La
 * bajada es la voz del manifiesto: directa, sin disculpas de más. */
const TEXTOS_DE_OPINAR = {
  titulo: "Ayúdanos a mejorar Según la IA",
  bajada: "Según la IA está en desarrollo y siempre se pueden incorporar mejoras y actualizaciones. Cuéntanos qué crees que hay que ajustar: leemos cada comentario y lo usamos para corregir esta herramienta.",
  tipos: "¿Sobre qué es?",
  cita: "Sobre el texto que seleccionaste",
  comentario: "Cuéntanos qué viste",
  ayuda: "Qué encontraste y qué esperabas ver. Con tus palabras está bien: no hace falta que sea técnico.",
  pantallazo: "Agregar una captura de pantalla",
  pantallazoAyuda: "Opcional. Antes de enviarla vas a ver la imagen.",
  cancelar: "Cancelar",
  enviar: "Enviar comentario",
};

/* Los topes, iguales a los del servidor. Están acá para poder AVISAR antes
 * de mandar; quien rechaza sigue siendo el servidor, que es el único que no
 * se puede saltar. Ninguno recorta: un comentario cortado en silencio se
 * lee como un comentario que la persona dejó a medias. */
const TOPE_DEL_COMENTARIO = 4000;
const TOPE_DE_LA_CITA = 2000;
const TOPE_DEL_PANTALLAZO = 2000000;

/* Los anchos a los que se reescala la captura, del mejor al peor. Una
 * pantalla de retina da un PNG de varios megabytes, y el tope del servidor
 * es duro: se baja de ancho hasta que entre, y si no entra se dice. */
const ANCHOS_DEL_PANTALLAZO = [1280, 960, 720];

/* El movimiento del formulario: nace del botón y vuelve a él. Abrir tarda
 * un poco más que cerrar porque al abrir hay algo que leer; al cerrar, la
 * persona ya decidió y esperar es estorbo. Con `prefers-reduced-motion`,
 * nada se desplaza ni cambia de tamaño: el formulario aparece y se va con
 * un fundido, en su lugar. */
const OPINAR_ABRIR_MS = 340;
const OPINAR_CERRAR_MS = 240;
const OPINAR_FUNDIDO_MS = 160;
const OPINAR_CURVA = "cubic-bezier(.2, .8, .2, 1)";

let CITA_AL_ABRIR = "";
/* El PNG listo para mandar, o `null`. Vive acá y no en el DOM porque lo que
 * se manda son bytes y lo que se muestra es una URL de objeto. */
let PANTALLAZO = null;
let PANTALLAZO_URL = null;

/** Lo que haya seleccionado, como texto plano. */
function seleccionActual() {
  try {
    return String(window.getSelection ? window.getSelection() : "").trim();
  } catch {
    /* Hay navegadores que tiran en documentos sin selección viva. Quedarse
     * sin cita es perder una comodidad; quedarse sin botón, no. */
    return "";
  }
}

/** Arma el botón flotante y el formulario, una sola vez.
 *
 *  Cuelgan de `<body>` y no de `#vista`, que es lo que cada vista
 *  reemplaza: así el botón está en las cuatro pantallas sin que ninguna
 *  tenga que acordarse de ponerlo.
 */
function montarOpinar() {
  if ($("#opinar-btn")) return;

  const boton = el("button", "opinar-btn", "Opinar");
  boton.type = "button";
  boton.id = "opinar-btn";
  boton.title = "Cuéntanos qué viste en esta pantalla";
  boton.setAttribute("aria-haspopup", "dialog");
  boton.setAttribute("aria-expanded", "false");
  boton.setAttribute("aria-controls", "opinar");
  /* La selección se lee en `pointerdown`, antes de que el click se la
   * lleve.
   *
   * **Lo que se midió, para que nadie lo tome por más de lo que es.** En
   * Chrome —sonda del 2026-10-02 sobre esta misma pantalla— la selección
   * sigue viva en `pointerdown`, en `mousedown` y TAMBIÉN en `click`: se
   * colapsa recién después de que corren los manejadores. O sea que en
   * Chrome leerla acá o leerla en el click da lo mismo, y no hay forma de
   * ver fallar esta línea con un test. Queda porque el orden no es igual
   * en todos los motores y porque leerla lo más temprano posible no cuesta
   * nada; el `||` de `abrirOpinar` cubre el camino de teclado, donde no hay
   * `pointerdown`. Está reportado como mutante que sobrevive. */
  boton.addEventListener("pointerdown", () => { CITA_AL_ABRIR = seleccionActual(); });
  boton.addEventListener("click", () => abrirOpinar());

  /* El fondo es un elemento propio y no el del panel: así se funde solo,
   * mientras la caja hace su propio movimiento encima. */
  const fondo = el("div", "opinar-fondo");
  fondo.addEventListener("click", () => cerrarOpinar());

  const caja = el("div", "opinar-caja");
  caja.id = "opinar-caja";
  caja.setAttribute("role", "dialog");
  caja.setAttribute("aria-modal", "true");
  caja.setAttribute("aria-labelledby", "opinar-titulo");
  caja.setAttribute("aria-describedby", "opinar-bajada");
  caja.tabIndex = -1;

  const panel = el("div", "opinar-panel");
  panel.id = "opinar";
  panel.hidden = true;
  panel.append(fondo, caja);

  /* El contenido va en su propia capa: la caja se recorta desde el botón y
   * el contenido aparece cuando ya hay lugar para leerlo. */
  const cuerpo = el("div", "opinar-contenido");
  caja.append(cuerpo);

  const cabeza = el("header", "opinar-cabeza");
  const titulo = el("h2", "opinar-titulo", TEXTOS_DE_OPINAR.titulo);
  titulo.id = "opinar-titulo";
  const bajada = el("p", "opinar-bajada", TEXTOS_DE_OPINAR.bajada);
  bajada.id = "opinar-bajada";
  cabeza.append(titulo, bajada);
  cuerpo.append(cabeza);

  const cita = el("figure", "opinar-cita");
  cita.id = "opinar-cita";
  cita.hidden = true;
  const citaPie = el("figcaption", "opinar-cita-pie");
  citaPie.append(el("span", null, TEXTOS_DE_OPINAR.cita));
  const quitarCita = el("button", "opinar-enlace", "Quitar la cita");
  quitarCita.type = "button";
  quitarCita.addEventListener("click", () => ponerCita(""));
  citaPie.append(quitarCita);
  const citaTexto = el("blockquote", "opinar-cita-texto");
  citaTexto.id = "opinar-cita-texto";
  cita.append(citaPie, citaTexto);
  cuerpo.append(cita);

  const grupo = el("fieldset", "opinar-tipos");
  grupo.append(el("legend", "opinar-rotulo", TEXTOS_DE_OPINAR.tipos));
  const tarjetas = el("div", "opinar-tarjetas");
  TIPOS_DE_OPINION.forEach(([valor, etiqueta, detalle], i) => {
    const lab = el("label", "opinar-tipo");
    const radio = document.createElement("input");
    radio.type = "radio";
    radio.name = "opinar-tipo";
    radio.value = valor;
    if (i === 0) radio.checked = true;
    const textos = el("span", "opinar-tipo-textos");
    textos.append(el("span", "opinar-tipo-nombre", etiqueta),
                  el("span", "opinar-tipo-detalle", detalle));
    lab.append(radio, textos);
    tarjetas.append(lab);
  });
  grupo.append(tarjetas);
  cuerpo.append(grupo);

  const campo = el("div", "opinar-campo");
  const rotulo = el("label", "opinar-rotulo", TEXTOS_DE_OPINAR.comentario);
  rotulo.htmlFor = "opinar-texto";
  const ayuda = el("p", "opinar-ayuda", TEXTOS_DE_OPINAR.ayuda);
  ayuda.id = "opinar-ayuda";
  const texto = document.createElement("textarea");
  texto.id = "opinar-texto";
  texto.className = "opinar-texto";
  texto.rows = 5;
  texto.setAttribute("aria-describedby", "opinar-ayuda opinar-cuenta");
  /* Sin `maxlength`: recorta un pegado sin avisar, que es exactamente lo
   * que no puede pasar. El largo se dice al lado y el servidor rechaza. */
  const cuenta = el("p", "opinar-cuenta");
  cuenta.id = "opinar-cuenta";
  const contar = () => {
    cuenta.textContent = `${texto.value.length} de ${TOPE_DEL_COMENTARIO}`;
    cuenta.classList.toggle("pasado", texto.value.length > TOPE_DEL_COMENTARIO);
  };
  texto.addEventListener("input", contar);
  campo.append(rotulo, ayuda, texto, cuenta);
  cuerpo.append(campo);

  const foto = el("div", "opinar-foto");
  const tomar = el("button", "opinar-secundario", TEXTOS_DE_OPINAR.pantallazo);
  tomar.type = "button";
  tomar.id = "opinar-tomar";
  tomar.addEventListener("click", () => agregarPantallazo(tomar));
  const fotoAyuda = el("span", "opinar-ayuda", TEXTOS_DE_OPINAR.pantallazoAyuda);
  const previa = el("figure", "opinar-previa");
  previa.id = "opinar-previa";
  previa.hidden = true;
  foto.append(tomar, fotoAyuda, previa);
  cuerpo.append(foto);

  /* El aviso vive en el pie, pegado abajo junto a «Enviar», y no al final
   * del contenido: con el formulario más alto que la ventana quedaba bajo
   * el pliegue, y apretar Enviar con el comentario vacío parecía no hacer
   * nada (visto en la pantalla el 2026-10-28). */
  const aviso = el("p", "opinar-aviso");
  aviso.id = "opinar-aviso";
  aviso.setAttribute("role", "status");

  const pie = el("div", "opinar-pie");
  pie.append(aviso);
  const enviar = el("button", "btn-opinar", TEXTOS_DE_OPINAR.enviar);
  enviar.type = "button";
  enviar.id = "opinar-enviar";
  enviar.addEventListener("click", () => enviarOpinion(enviar));
  const cancelar = el("button", "opinar-secundario", TEXTOS_DE_OPINAR.cancelar);
  cancelar.type = "button";
  cancelar.id = "opinar-cancelar";
  cancelar.addEventListener("click", () => cerrarOpinar());
  pie.append(cancelar, enviar);
  cuerpo.append(pie);

  /* Escape cierra, y el Tab no se escapa del formulario: con `aria-modal`
   * lo de atrás no existe para el lector de pantalla, y un foco que se va
   * detrás del fondo es un foco que la persona no ve dónde quedó. */
  document.addEventListener("keydown", (e) => {
    if (panel.hidden || panel.dataset.estado === "cerrando") return;
    if (e.key === "Escape") { e.preventDefault(); cerrarOpinar(); return; }
    if (e.key === "Tab") encerrarElFoco(e, caja);
  });

  document.body.append(boton, panel);
  contar();
}

/** El Tab da la vuelta dentro de la caja, en las dos direcciones. */
function encerrarElFoco(e, caja) {
  const enfocables = [...caja.querySelectorAll(
    "button:not([disabled]), textarea, input[type='radio']:checked")]
    .filter((n) => !n.closest("[hidden]"));
  if (!enfocables.length) return;
  const primero = enfocables[0];
  const ultimo = enfocables[enfocables.length - 1];
  const dentro = caja.contains(document.activeElement);
  if (e.shiftKey && (document.activeElement === primero || !dentro)) {
    e.preventDefault(); ultimo.focus();
  } else if (!e.shiftKey && (document.activeElement === ultimo || !dentro)) {
    e.preventDefault(); primero.focus();
  }
}

function ponerCita(t) {
  const caja = $("#opinar-cita");
  $("#opinar-cita-texto").textContent = t;
  caja.hidden = !t;
}

function sinMovimiento() {
  try {
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  } catch {
    return false;
  }
}

/** El recorte de la caja que la deja del tamaño y en el lugar del botón.
 *
 *  Se anima `clip-path` y no `transform: scale`: escalar aplasta el texto
 *  mientras crece y lo deja borroso en cada cuadro; recortar muestra el
 *  formulario ya armado, en su tamaño, cada vez más grande. Las cuatro
 *  distancias salen de medir los dos elementos, no de constantes: el botón
 *  cambia de lugar en el teléfono y la caja, de tamaño. */
function recorteDelBoton(caja) {
  const b = $("#opinar-btn").getBoundingClientRect();
  const c = caja.getBoundingClientRect();
  const arriba = Math.max(0, b.top - c.top);
  const derecha = Math.max(0, c.right - b.right);
  const abajo = Math.max(0, c.bottom - b.bottom);
  const izquierda = Math.max(0, b.left - c.left);
  return `inset(${arriba}px ${derecha}px ${abajo}px ${izquierda}px round ${b.height / 2}px)`;
}

/** Mueve el formulario entre «botón» y «abierto». `abrir` dice hacia dónde.
 *  Devuelve una promesa que se cumple al terminar, o al instante si no hay
 *  con qué animar. */
function moverOpinar(abrir) {
  const panel = $("#opinar");
  const caja = $("#opinar-caja");
  const fondo = panel.querySelector(".opinar-fondo");
  const contenido = caja.querySelector(".opinar-contenido");
  /* Sin alguna de las piezas, o sin Web Animations, no hay qué mover: el
   * formulario abre y cierra igual, sin transición. */
  if (!caja || !fondo || !contenido || !caja.animate) return Promise.resolve();
  [caja, fondo, contenido].forEach((n) => n.getAnimations?.().forEach((a) => a.cancel()));

  const quieto = sinMovimiento();
  panel.dataset.movimiento = quieto ? "fundido" : "desde-el-boton";
  const duracion = quieto ? OPINAR_FUNDIDO_MS : (abrir ? OPINAR_ABRIR_MS : OPINAR_CERRAR_MS);
  const opciones = { duration: duracion, easing: OPINAR_CURVA, fill: "both" };
  /* Cerrar es abrir al revés. Los cuadros con `offset` se espejan (1 − o):
   * invertidos tal cual quedarían en orden decreciente, y `animate` lanza. */
  const ida = (cuadros) => (abrir ? cuadros : [...cuadros].reverse().map((c) =>
    ("offset" in c ? { ...c, offset: 1 - c.offset } : c)));

  const animaciones = [];
  try {
    animaciones.push(fondo.animate(ida([{ opacity: 0 }, { opacity: 1 }]), opciones));
    if (quieto) {
      animaciones.push(caja.animate(ida([{ opacity: 0 }, { opacity: 1 }]), opciones));
    } else {
      const estilo = getComputedStyle(caja);
      const radio = estilo.borderTopLeftRadius || "0px";
      animaciones.push(caja.animate(ida([
        { clipPath: recorteDelBoton(caja), backgroundColor: getComputedStyle($("#opinar-btn")).backgroundColor },
        { clipPath: `inset(0px 0px 0px 0px round ${radio})`, backgroundColor: estilo.backgroundColor },
      ]), opciones));
      /* El contenido llega cuando la caja ya tiene lugar para él, y se va
       * primero al cerrar: un formulario a medio recortar con la letra
       * encima es ruido. */
      animaciones.push(contenido.animate(ida([
        { opacity: 0, offset: 0 }, { opacity: 0, offset: 0.5 }, { opacity: 1, offset: 1 },
      ]), opciones));
    }
  } catch {
    /* Una animación que no se pudo armar no puede dejar el formulario
     * trabado a medio abrir o a medio cerrar: se salta al final. */
    animaciones.forEach((a) => a.cancel());
    return Promise.resolve();
  }
  return Promise.all(animaciones.map((a) => a.finished.catch(() => null))).then(() => {
    /* Sin el `fill` quedaría pegado el último cuadro: la caja recortada al
     * tamaño del botón la próxima vez que se mide. */
    animaciones.forEach((a) => a.cancel());
  });
}

function abrirOpinar() {
  const panel = $("#opinar");
  if (!panel.hidden && panel.dataset.estado !== "cerrando") return;
  const cita = CITA_AL_ABRIR || seleccionActual();
  CITA_AL_ABRIR = "";
  ponerCita(cita);
  descartarPantallazo();
  $("#opinar-aviso").textContent = "";
  $("#opinar-aviso").classList.remove("malo");
  panel.hidden = false;
  panel.dataset.estado = "abriendo";
  $("#opinar-btn").setAttribute("aria-expanded", "true");
  /* El foco entra a la elección de tipo, arriba de todo, y no al cuadro de
   * texto: en el teléfono, enfocar el texto abre el teclado y tapa lo que
   * el formulario tiene para decir antes de pedir nada. */
  ($("input[name='opinar-tipo']:checked") || $("#opinar-caja")).focus({ preventScroll: true });
  $("#opinar-caja").scrollTop = 0;
  moverOpinar(true).then(() => {
    if (panel.dataset.estado === "abriendo") panel.dataset.estado = "abierto";
  });
}

function cerrarOpinar() {
  const panel = $("#opinar");
  if (panel.hidden || panel.dataset.estado === "cerrando") return;
  panel.dataset.estado = "cerrando";
  const boton = $("#opinar-btn");
  boton.setAttribute("aria-expanded", "false");
  /* El foco vuelve al botón apenas se decide cerrar, no al final del
   * movimiento: quien cierra con Escape y sigue con el teclado no tiene
   * por qué esperar a que termine una animación. */
  boton.focus({ preventScroll: true });
  return moverOpinar(false).then(() => {
    if (panel.dataset.estado !== "cerrando") return;
    panel.hidden = true;
    delete panel.dataset.estado;
  });
}

/* ── El pantallazo ────────────────────────────────────────────────────────
 *
 * **Captura nativa del navegador, no rasterización del DOM.** Una librería
 * tipo html2canvas vuelve a dibujar la página a mano y el SVG escrito a
 * mano de la araña sale roto en la foto sin estar roto en la pantalla: eso
 * genera reportes de defectos que no existen, que es peor que no tener
 * foto. Esto son píxeles de verdad.
 *
 * **Nunca se captura sola.** Solo detrás de este clic, y el diálogo del
 * navegador es del navegador: nadie puede saltárselo.
 */

/** Un cuadro de la pantalla como PNG, o `{motivo}` si no se pudo. */
async function tomarPantallazo() {
  const medios = navigator.mediaDevices;
  if (!medios || !medios.getDisplayMedia) {
    return { motivo: "Este navegador no sabe capturar la pantalla. El comentario se manda igual." };
  }
  let flujo;
  try {
    flujo = await medios.getDisplayMedia({
      video: { displaySurface: "browser" },
      audio: false,
      /* Le pide al navegador que ofrezca ESTA pestaña primero. Firefox no
       * lo conoce y lo ignora; ahí el diálogo sale igual y la vista previa
       * es lo que evita adjuntar algo que no era el panel. */
      preferCurrentTab: true,
      selfBrowserSurface: "include",
      surfaceSwitching: "exclude",
    });
  } catch {
    /* Cancelar el diálogo es una decisión, no un error. */
    return { motivo: "" };
  }
  try {
    const cuadro = await unCuadro(flujo);
    const png = await aPngQueEntre(cuadro);
    if (!png) {
      return { motivo: "La captura es demasiado grande, incluso reducida. Envía el comentario sin la imagen." };
    }
    return { png };
  } catch {
    return { motivo: "No se pudo armar la imagen. El comentario se manda igual." };
  } finally {
    /* `stop()` apenas se tiene el cuadro, y no al cerrar el formulario: si
     * no, el navegador deja encendido el indicador de «estás compartiendo
     * la pantalla» y la persona cree —con razón— que la seguimos mirando. */
    flujo.getTracks().forEach((p) => p.stop());
  }
}

/** UN cuadro del flujo: `ImageBitmap` donde se pueda, `<video>` si no. */
async function unCuadro(flujo) {
  const pista = flujo.getVideoTracks()[0];
  if (window.ImageCapture) {
    try {
      return await new ImageCapture(pista).grabFrame();
    } catch {
      /* Hay combinaciones donde `grabFrame` no anda sobre una captura de
       * pantalla. El camino del `<video>` sirve en todas. */
    }
  }
  const v = document.createElement("video");
  v.srcObject = flujo;
  v.muted = true;
  v.playsInline = true;
  await v.play();
  await new Promise((ok) => requestAnimationFrame(() => requestAnimationFrame(ok)));
  if (!v.videoWidth) throw new Error("el cuadro llegó vacío");
  return v;
}

/** El cuadro → PNG dentro del tope, reescalando. `null` si no entra. */
async function aPngQueEntre(cuadro) {
  const w = cuadro.videoWidth || cuadro.width;
  const h = cuadro.videoHeight || cuadro.height;
  for (const ancho of ANCHOS_DEL_PANTALLAZO) {
    const escala = Math.min(1, ancho / w);
    const lienzo = document.createElement("canvas");
    lienzo.width = Math.max(1, Math.round(w * escala));
    lienzo.height = Math.max(1, Math.round(h * escala));
    lienzo.getContext("2d").drawImage(cuadro, 0, 0, lienzo.width, lienzo.height);
    const png = await new Promise((ok) => lienzo.toBlob(ok, "image/png"));
    if (png && png.size <= TOPE_DEL_PANTALLAZO) return png;
  }
  return null;
}

async function agregarPantallazo(boton) {
  boton.disabled = true;
  boton.textContent = "Capturando…";
  const aviso = $("#opinar-aviso");
  try {
    const r = await tomarPantallazo();
    if (r.png) {
      mostrarPantallazo(r.png);
      aviso.textContent = "";
      aviso.classList.remove("malo");
    } else if (r.motivo) {
      aviso.textContent = r.motivo;
      aviso.classList.remove("malo");
    }
  } finally {
    boton.disabled = false;
    boton.textContent = PANTALLAZO ? "Cambiar la captura de pantalla" : TEXTOS_DE_OPINAR.pantallazo;
  }
}

/** La vista previa. Es lo ÚNICO que evita adjuntar sin querer otra ventana:
 *  el diálogo del navegador deja elegir cualquiera, y el panel no puede
 *  saber cuál eligieron. */
function mostrarPantallazo(png) {
  descartarPantallazo();
  PANTALLAZO = png;
  PANTALLAZO_URL = URL.createObjectURL(png);
  const previa = $("#opinar-previa");
  const img = document.createElement("img");
  img.src = PANTALLAZO_URL;
  img.alt = "Vista previa de la captura de pantalla que se va a enviar";
  const pie = el("figcaption", "opinar-previa-pie");
  pie.append(el("span", null, "Revisa que sea esto lo que quieres enviar."));
  const quitar = el("button", "opinar-enlace", "Descartar la captura de pantalla");
  quitar.type = "button";
  quitar.addEventListener("click", () => {
    descartarPantallazo();
    $("#opinar-tomar").textContent = TEXTOS_DE_OPINAR.pantallazo;
  });
  pie.append(quitar);
  /* El pie va ARRIBA de la imagen y no debajo. Es donde vive «Descartar»,
   * y debajo de una captura apaisada quedaba tapado por el pie del
   * formulario, que está pegado abajo — visto en la pantalla el
   * 2026-10-02. Un botón de descartar que no se ve es una captura que se
   * manda sin querer, que es justo lo que la vista previa vino a evitar. */
  previa.replaceChildren(pie, img);
  previa.hidden = false;
}

function descartarPantallazo() {
  if (PANTALLAZO_URL) URL.revokeObjectURL(PANTALLAZO_URL);
  PANTALLAZO = null;
  PANTALLAZO_URL = null;
  const previa = $("#opinar-previa");
  if (previa) { previa.replaceChildren(); previa.hidden = true; }
}

/** Los bytes a base64, por tandas.
 *
 *  `String.fromCharCode(...bytes)` de un megabyte revienta la pila de
 *  argumentos del intérprete, y lo hace solo con capturas grandes: el error
 *  aparecería en la máquina de otro. */
async function aBase64(blob) {
  const bytes = new Uint8Array(await blob.arrayBuffer());
  const tanda = 0x8000;
  let crudo = "";
  for (let i = 0; i < bytes.length; i += tanda) {
    crudo += String.fromCharCode.apply(null, bytes.subarray(i, i + tanda));
  }
  return btoa(crudo);
}

/* ── El envío ─────────────────────────────────────────────────────────── */

async function enviarOpinion(boton) {
  const aviso = $("#opinar-aviso");
  const texto = $("#opinar-texto");
  const cita = $("#opinar-cita-texto").textContent || "";
  const comentario = texto.value.trim();

  const malo = (m) => {
    aviso.textContent = m;
    aviso.classList.add("malo");
  };

  if (!comentario) return malo("Antes de enviar, cuéntanos qué viste: el comentario está vacío.");
  if (comentario.length > TOPE_DEL_COMENTARIO) {
    return malo(`El comentario tiene ${comentario.length} caracteres y el máximo es ${TOPE_DEL_COMENTARIO}. No se recorta nada: acórtalo.`);
  }
  if (cita.length > TOPE_DE_LA_CITA) {
    return malo(`La cita tiene ${cita.length} caracteres y el máximo es ${TOPE_DE_LA_CITA}. Quita la cita o selecciona un tramo más corto.`);
  }

  boton.disabled = true;
  boton.textContent = "Enviando…";
  aviso.classList.remove("malo");
  aviso.textContent = "";
  try {
    const cuerpo = {
      tipo: ($("input[name='opinar-tipo']:checked") || {}).value || "otro",
      comentario,
      cita,
      /* La dirección sale del ÚNICO traductor de estado a URL que tiene
       * este archivo. Reconstruirla acá sería un segundo sitio que puede
       * quedarse atrás. */
      ruta: rutaAHash(ruta),
      viewport: `${window.innerWidth}x${window.innerHeight}`,
      user_agent: navigator.userAgent,
    };
    if (PANTALLAZO) cuerpo.imagen_png = await aBase64(PANTALLAZO);

    const r = await pedirCrudo("/api/feedback", {
      method: "POST",
      headers: {
        Authorization: `Bearer ${TOKEN}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify(cuerpo),
    });
    if (r.status === 429) return malo(TEXTO_CUOTA);
    if (!r.ok) {
      const e = await r.json().catch(() => ({}));
      /* Un 401 o un 403 acá no se arreglan desde el formulario: el que sabe
       * montar el login es el gate, y abrirlo por debajo de un modal sería
       * dejar dos pantallas peleando por el foco. Se dice qué pasó. */
      if (r.status === 401 || r.status === 403) {
        return malo("Tu sesión ya no sirve para enviar. Recarga la página y vuelve a entrar; lo que escribiste sigue aquí hasta que recargues.");
      }
      return malo(e?.error?.message || `No se pudo enviar: ${r.status}`);
    }
    const ok = await r.json();
    cerrarOpinar();
    texto.value = "";
    $("#opinar-cuenta").textContent =
      `${texto.value.length} de ${TOPE_DEL_COMENTARIO}`;
    descartarPantallazo();
    $("#opinar-tomar").textContent = TEXTOS_DE_OPINAR.pantallazo;
    decirGracias(ok);
  } catch (e) {
    malo(`No se pudo enviar: ${e.message}. Lo que escribiste sigue aquí.`);
  } finally {
    boton.disabled = false;
    boton.textContent = TEXTOS_DE_OPINAR.enviar;
  }
}

/** El acuse, fuera del formulario, que ya se cerró.
 *
 *  Lleva el aviso del servidor cuando lo hay —hoy, que el comentario quedó
 *  guardado pero el pantallazo no se pudo subir—. Perder el texto por
 *  perder la foto sería absurdo, y callarlo sería peor: la persona creería
 *  que mandó una captura que no está. */
function decirGracias(ok) {
  const n = el("div", "opinar-gracias");
  n.setAttribute("role", "status");
  n.append(el("p", null, ok && ok.duplicado
    ? "Ese comentario ya nos había llegado. Gracias igual."
    : "Gracias por tu aporte. Ya nos llegó y lo vamos a revisar."));
  if (ok && ok.aviso) n.append(el("p", "opinar-gracias-aviso", ok.aviso));
  document.body.append(n);
  setTimeout(() => n.remove(), 6000);
}

/* ── La cabecera común (modo interno) ─────────────────────────────────────
 *
 * En la entrada interna la cabecera es la común (logo, selector de medición,
 * menú y cuenta), que se publica en `window.Cabecera` (`/comun/cabecera.js`,
 * del mismo origen). Si no cargó, el panel conserva su propia cabecera y
 * sigue funcionando: la cabecera común es un agregado, no una condición.
 *
 * Al cambiar de medición la cabecera pregunta al panel dónde está
 * (`ubicacion`: el rubro y la marca en pantalla), pide el universo de la otra
 * medición con la credencial del panel (`token`) y avisa en `window` con
 * `cabecera:medicion` (`{desde, hasta, rubro, marca, destino}`). El panel lo
 * escucha y completa el rubro y la marca si vinieran vacíos (el evento es
 * síncrono: quien lo emite ve el detalle completo al volver). */

/** La medición de este panel, del prefijo (`/m/2026-11` → `2026-11`). */
const MEDICION = (BASE.match(/^\/m\/([^/]+)$/) || [])[1] || null;
let CABECERA_COMUN_PEDIDA = false;

/** El rubro y la marca en pantalla (`null` lo que no hay). */
function posicionActual() {
  const r = ruta || {};
  const marca = r.brand_id || null;
  const deLaFicha = FICHA && marca && FICHA.bid === marca && FICHA.d ? FICHA.d.category_id : null;
  return { rubro: r.categoria || deLaFicha || null, marca };
}

/** Los permisos de la cuenta (`/yo`, en la raíz del origen). Si no
 *  contesta, solo el panel. */
async function permisosDeLaCuenta() {
  try {
    const r = await pedirCrudo("/yo", { headers: { Authorization: `Bearer ${TOKEN}` } }, { raiz: true });
    const d = r.ok ? await r.json() : null;
    return d && Array.isArray(d.permisos) ? d.permisos : ["panel.ver"];
  } catch { return ["panel.ver"]; }
}

async function montarCabeceraComun() {
  if (!MODO_INTERNO || CABECERA_COMUN_PEDIDA) return;
  CABECERA_COMUN_PEDIDA = true;
  window.addEventListener("cabecera:medicion", (e) => {
    const d = e && e.detail;
    if (!d || typeof d !== "object") return;
    const p = posicionActual();
    if (d.rubro == null) d.rubro = p.rubro;
    if (d.marca == null) d.marca = p.marca;
  });
  window.PanelInterno = { posicion: posicionActual, medicion: MEDICION };
  const C = window.Cabecera;
  if (!C || typeof C.montar !== "function") return;
  try {
    C.montar({
      medicion: MEDICION, seccion: "panel", permisos: await permisosDeLaCuenta(),
      ubicacion: posicionActual,
      token: () => TOKEN,
      alSalir: AUTH_DESACTIVADA ? undefined : () => { salir(); },
    });
    document.documentElement.setAttribute("data-cabecera", "comun");
    window.dispatchEvent(new Event("resize"));
  } catch (e) {
    console.warn("[cabecera común]", e);
  }
}

/* ── Arranque ───────────────────────────────────────────────────────────── */

async function arrancar() {
  montarFicha();
  /* La cabecera se arma ANTES del login: la pantalla de ingreso también la
   * muestra, y sin esto en el teléfono quedaban a la vista, montados unos
   * sobre otros, los enlaces y el tema que van dentro del menú. */
  montarTema();
  menuDeCabecera();
  try {
    const rc = await pedirCrudo("/auth/config");
    /* Sin la configuración no se sabe si el host es público, y caer al
     * login sería mostrarle un acceso a quien solo tiene que esperar. */
    if (rc.status === 429) {
      errorDeCuota();
      $("#vista").replaceChildren(el("p", "vacio", TEXTO_CUOTA));
      return;
    }
    const cfg = await rc.json();
    FIREBASE = cfg.firebase || null;
    AUTH_DESACTIVADA = cfg.auth_desactivada === true;
    MODO_PUBLICO = cfg.publico === true;
    aplicarConfigDeRespuestas(cfg);
  } catch { /* sin config el login va a fallar con su propio mensaje */ }
  /* El gate se salta SOLO si el servidor declaró que no hay auth. El valor
   * por defecto es `false`: si `/auth/config` no responde o no trae el
   * campo, se pide credencial igual. Falla cerrado. */
  if (AUTH_DESACTIVADA) TOKEN = "local";
  else if (!MODO_PUBLICO) await entrar();
  await cargarElPanel();
}

/** El panel entero, ya con credencial. Se llama al arrancar y DE NUEVO
 *  después de volver a entrar tras una salida.
 *
 *  Está partido de `arrancar` justamente por eso: lo de arriba —leer
 *  `/auth/config`, decidir si hay auth— pasa una vez por carga de página y
 *  no cambia al cambiar de persona; lo de acá pasa una vez por SESIÓN. Con
 *  las dos mitades juntas, volver a entrar después de salir dejaba la
 *  pantalla vacía detrás de un gate ya cerrado. */
async function cargarElPanel() {
  /* El encabezado de procedencia sale de la MISMA llamada que el selector
   * de categorías: una sola ida al servidor, y si esa ida falla el
   * encabezado se oculta junto con el resto en vez de quedar afirmando de
   * qué corrida son unas cifras que no llegaron. */
  pintarCorrida(null);
  pintarMedicion(null);
  pintarVeredicto(null);
  /* El botón de opinar se monta ANTES de pedir el primer dato, y a
   * propósito: la pantalla sobre la que más urge poder opinar es la que no
   * cargó. Montarlo después del `try` lo dejaría fuera justo ahí. Va detrás
   * del login porque el envío necesita credencial; antes de eso, lo que se
   * ve es el gate. */
  montarOpinar();
  $("#opinar-btn").hidden = MODO_PUBLICO;
  montarSalir();
  montarTema();
  montarCabecera();
  /* Sin esperarla: el contenido no depende de la cabecera común. */
  montarCabeceraComun();
  try {
    /* La grilla se pide a la vez que las categorías, no detrás: la primera
     * pantalla las necesita a las dos y cada una tarda lo suyo. Solo si la
     * dirección va a pintar la grilla. */
    const categorias = pedir("/api/categorias");
    const ir = hashARuta(location.hash);
    if (ir && (ir.vista === "grilla" || ir.vista === "categoria")) precargarGrilla();
    const d = await categorias;
    pintarCorrida(d.corrida);
    pintarMedicion(d.medicion);
    /* La vista inicial la decide la URL y no el ranking: un enlace pegado
     * tiene que llegar a donde apunta, y recargar tiene que dejarte donde
     * estabas. El oyente se registra ACÁ y no al cargar el archivo porque
     * `pintarRuta` necesita la corrida cargada: `/api/categorias` trae la
     * procedencia que se pinta en la cabecera.
     *
     * Y se registra UNA sola vez por carga de página: esta función corre
     * otra vez cuando alguien vuelve a entrar después de salir, y un
     * segundo oyente sobre el mismo evento pinta cada navegación dos
     * veces. */
    if (!OYENDO_EL_HASH) {
      OYENDO_EL_HASH = true;
      window.addEventListener("hashchange", irAlHash);
    }
    await irAlHash();
    /* El veredicto, DESPUÉS de la primera pantalla y sin bloquearla.
     * `/api/validacion` corre las invariantes completas contra BigQuery:
     * delante del contenido sería un round-trip caro para un rótulo de
     * cabecera, y el contenido es lo que la gente vino a ver.
     *
     * Y sin `await` ni `catch` que tumbe nada: si la validación falla o
     * tarda, el panel queda servido y el chip simplemente no se dibuja.
     * Un veredicto que no se pudo medir no es un veredicto negativo. */
    /* En el host público no se pide: el chip es un aviso para el equipo
     * y la ruta exige sesión (`RUTAS_ABIERTAS`, servidor). */
    if (!MODO_PUBLICO) veredictoAlVuelo();
  } catch (e) {
    $("#vista").replaceChildren(el("p", "vacio",
      e && e.codigo === "cuota" ? TEXTO_CUOTA : `No se pudo cargar: ${e.message}`));
  }
}

/** Pide el veredicto y lo pinta. No propaga: ver `cargarElPanel`. */
function veredictoAlVuelo() {
  return pedir("/api/validacion")
    .then((d) => pintarVeredicto((d.invariante_de_menciones || {}).veredicto))
    .catch(() => pintarVeredicto(null));
}

/* Cuando terminan de cargar las letras propias (Outfit), lo que se midió con
 * la letra de reemplazo cambia de alto —el aviso de cookies, la cabecera—:
 * un `resize` hace que cada uno vuelva a medirse por su camino de siempre. */
if (typeof document !== "undefined" && document.fonts && typeof document.fonts.addEventListener === "function") {
  document.fonts.addEventListener("loadingdone", () => window.dispatchEvent(new Event("resize")));
}

window.addEventListener("DOMContentLoaded", arrancar);
