/* Tutorial con cursor en los gráficos de la ficha.
 *
 * Un cursor animado recorre la araña, la franja, las barras por plataforma y el
 * carrusel de tipos de fuente. En la araña y las barras «toca» dos puntos y abre sus
 * globos (los mismos del gráfico: se dispara el `pointerenter` real de cada punto). En
 * la franja toca un vecino de la marca de la ficha y muestra que la pista se desliza
 * de lado; en el carrusel muestra un tipo y vuelve a «Todas las fuentes». Junto al
 * cursor, una frase corta dice qué hacer.
 *
 * Se detiene cuando la persona usa el gráfico de verdad: lo toca, mueve el mouse sobre
 * él, pulsa una tecla, deja el mouse encima medio segundo o usa el zoom o la pista de
 * una franja. El carrusel solo se detiene con sus flechas o al elegir un tipo. Quien
 * aprende un gráfico ya no ve el tutorial de ese tipo en ninguna tarjeta durante 24
 * horas: lo aprendido se recuerda en el navegador (`localStorage`, clave
 * `tutorial.aprendidos`, `{tipo: instante}`) y pasadas 24 horas el tutorial de ese tipo
 * vuelve; al usarlo otra vez se renueva. Si el navegador no deja guardar (modo privado,
 * datos bloqueados), se recuerda solo mientras dure la visita.
 *
 * Corre un solo tutorial a la vez (el turno): el que empieza una vuelta toma el turno y
 * lo suelta al terminarla, al salir de pantalla, al quedarse sin puntos que tocar o al
 * apagarse. Los demás esperan en fila, por orden de llegada: si no, el que sondea primero
 * se lo lleva y un gráfico puede quedarse sin su vuelta durante minutos. Red de seguridad:
 * el dueño da un pulso en cada paso; un turno sin pulso por más de `VENCE_MS` se da por
 * perdido (el dueño se trabó, cualquiera sea la causa) y el que espera lo toma y oculta el
 * cursor del anterior. Si el anterior despierta sin el turno, abandona su vuelta.
 *
 * Vive fuera del resto de la página y se engancha al DOM ya pintado: observa `#vista`
 * y no toca a `app.js` ni a `rubros.js` (usa solo lo que los gráficos dejan para él:
 * `caja._demo` de la franja y `_carMostrar` del carrusel). Reglas:
 *  - Con movimiento reducido no corre.
 *  - No corre en la comparación (`.ficha.comparando` ni `.ficha.con-cartera`).
 *  - Al cambiar de ficha (o al desaparecer su gráfico) se detiene y no deja nada vivo:
 *    ni temporizadores, ni cuadros de animación, ni observadores.
 *  - No deja huella en el gráfico: el cursor vive en una capa propia sobre la página;
 *    al soltar un punto, todo lo que el globo cambió vuelve a como estaba, y lo que el
 *    tutorial movió (zoom, deslizamiento, tipo a la vista) se repone al terminar.
 *  - Sin animaciones ni transiciones de CSS: el cursor se mueve cuadro a cuadro.
 */
(() => {
  "use strict";

  const PISTAS = [
    { sel: ".arana-caja", tipo: "arana" },
    { sel: ".franja-caja", tipo: "franja" },
    { sel: ".sups-caja", tipo: "barras" },
    { sel: ".fuentes-citadas .cg-fuentes-din", tipo: "carrusel",
      /* El bloque es altísimo: se vigila solo la barra de tipos. */
      vigia: (c) => c.querySelector(":scope > .f-sub > .apilada"),
      /* Corre una vez cada vez que la barra entra en pantalla. */
      unaVez: true,
      /* Solo lo apagan las flechas o elegir un tipo (barra o leyenda): pasar el mouse,
       * tocar el texto o hacer scroll, no. */
      corta: (e) => !!(e.target.closest && e.target.closest(".cg-car-flecha, .apilada > i[data-tipo], .leyenda [data-tipo]")) },
  ];
  const ARRANQUE_MS = 500;    // desde que el gráfico se ve hasta el primer viaje
  const VIAJE_MS = 850;       // el cursor llega al punto
  const TOQUE_MS = 900;       // desde que sale hasta que toca
  const GLOBO_MS = 2000;      // el globo se queda abierto
  const ENTRE_MS = 400;       // entre un punto y el siguiente
  const DESCANSO_MS = 3500;   // tras recorrer los puntos, antes de repetir
  const REINTENTO_MS = 1200;  // si el gráfico aún no trae sus puntos
  const ESPERA_PARAR_MS = 600; // el mouse quieto sobre el gráfico
  const VAIVEN_MS = 1800;     // la franja va y vuelve
  const MARGEN_VAIVEN = 34;   // lo que la marca de la ficha aguanta antes del borde
  const TURNO_MS = 700;       // cada cuánto mira si el turno quedó libre
  const VENCE_MS = 12000;     // un turno sin pulso por más que esto se da por perdido (el paso más largo dura ~3,5 s)
  const NS_SVG = "http://www.w3.org/2000/svg";

  const reducido = () => !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  const telefono = () => !!(window.matchMedia && window.matchMedia("(max-width: 620px)").matches);
  const centroDe = (n) => { const r = n.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 }; };
  const comparando = (nodo) => {
    const f = nodo.closest ? nodo.closest(".ficha") : null;
    return !!f && (f.classList.contains("comparando") || f.classList.contains("con-cartera"));
  };
  const suave = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

  const activos = new Map();      // caja → su tutorial, mientras corre
  const registradas = new WeakSet(); // cajas que ya tuvieron (o tienen) tutorial
  const aprendidos = new Set();   // tipos que la persona ya usó (en esta visita o en las últimas 24 horas)
  const CLAVE_APRENDIDOS = "tutorial.aprendidos";
  const VIGENCIA_MS = 24 * 60 * 60 * 1000;
  let turno = null;               // el tutorial que está dando su vuelta (uno a la vez)
  const fila = [];                // los que esperan el turno, por orden de llegada
  let pulso = 0;                  // último paso del dueño del turno (performance.now)

  /* Lo aprendido que el navegador recuerda: `{tipo: instante}`. Cualquier fallo del
   * almacenamiento (o un contenido que no es lo esperado) se lee como «nada». */
  const leerMarcas = () => {
    try {
      const t = window.localStorage.getItem(CLAVE_APRENDIDOS);
      const o = t ? JSON.parse(t) : null;
      return o && typeof o === "object" && !Array.isArray(o) ? o : {};
    } catch (e) { return {}; }
  };
  const vigente = (v, ahora) => typeof v === "number" && Number.isFinite(v) && ahora - v >= 0 && ahora - v < VIGENCIA_MS;
  const marcasVigentes = (ahora) => {
    const m = leerMarcas(), out = {};
    for (const k of Object.keys(m)) if (vigente(m[k], ahora)) out[k] = m[k];
    return out;
  };
  /* Anota el tipo con su instante y deja fuera lo vencido o inválido. */
  const guardarMarca = (tipo) => {
    try {
      const ahora = Date.now(), m = marcasVigentes(ahora);
      m[tipo] = ahora;
      window.localStorage.setItem(CLAVE_APRENDIDOS, JSON.stringify(m));
    } catch (e) { /* sin almacenamiento: queda solo la visita */ }
  };
  const recordarAprendidos = () => { for (const k of Object.keys(marcasVigentes(Date.now()))) aprendidos.add(k); };
  recordarAprendidos();
  let capa = null;

  const CSS = `
.tuto-capa{position:fixed;left:0;top:0;width:0;height:0;z-index:40;pointer-events:none}
.tuto-cursor{position:absolute;left:0;top:0;width:0;height:0;opacity:0;pointer-events:none}
.tuto-anillo{position:absolute;left:-9px;top:-9px;width:18px;height:18px;box-sizing:border-box;border-radius:50%;border:1.5px solid #6b6b6b;background:rgba(107,107,107,.12);opacity:0}
.tuto-cursor svg{position:absolute;left:-2px;top:-1px;width:17px;height:17px;max-width:none;filter:drop-shadow(0 1px 2px rgba(48,48,48,.3))}
.tuto-txt{position:absolute;top:18px;left:16px;white-space:nowrap;padding:4px 11px;border-radius:999px;background:#fff;border:1.5px solid #6b6b6b;color:#464646;font:600 12px/1.3 var(--cg-sans,inherit);box-shadow:0 4px 14px rgba(44,44,44,.18)}
.tuto-txt[data-lado="izq"]{left:auto;right:12px}
@media (prefers-reduced-motion: reduce){.tuto-capa{display:none}}
`;

  function laCapa() {
    if (capa && capa.isConnected) return capa;
    if (!document.getElementById("tuto-estilos")) {
      const st = document.createElement("style");
      st.id = "tuto-estilos";
      st.textContent = CSS;
      document.head.append(st);
    }
    capa = document.createElement("div");
    capa.className = "tuto-capa";
    capa.setAttribute("aria-hidden", "true");
    document.body.append(capa);
    return capa;
  }

  function iconoCursor() {
    const s = document.createElementNS(NS_SVG, "svg");
    s.setAttribute("viewBox", "0 0 24 24");
    s.setAttribute("width", "17"); s.setAttribute("height", "17");
    s.setAttribute("aria-hidden", "true"); s.setAttribute("focusable", "false");
    const p = document.createElementNS(NS_SVG, "path");
    p.setAttribute("d", "M4 3l6.5 17 2.6-7.2L20.3 10z");
    p.setAttribute("fill", "#ffffff"); p.setAttribute("stroke", "#464646");
    p.setAttribute("stroke-width", "1.6"); p.setAttribute("stroke-linejoin", "round");
    s.append(p);
    return s;
  }

  /* Lo que el gráfico deja para el tutorial: mover la franja o mostrar un tipo. */
  const subDelCarrusel = (caja) => caja.querySelector(":scope > .f-sub");
  const demoDe = (tipo, caja) => {
    if (tipo === "franja") return caja._demo || null;
    if (tipo === "carrusel") { const s = subDelCarrusel(caja); return (s && s._demo) || null; }
    return null;
  };

  /* Qué hacer en cada gráfico. Cada objetivo: `punto` (adónde va el cursor, o `xy`),
   * `disparar` (el punto cuyo globo se abre), `texto` y `lado` (la frase junto al cursor),
   * `antes`/`accion` (lo que se muestra al llegar y al tocar), `espera` y `toque`.
   * Araña: la plataforma más fuerte y la más débil de la marca.
   * Franja: un vecino de la marca de la ficha, y el vaivén de la pista.
   * Barras: la plataforma con el puntaje más alto y la del más bajo.
   * Carrusel: muestra un tipo y vuelve a «Todas las fuentes». */
  function objetivosDe(tipo, caja) {
    if (tipo === "arana") {
      /* Solo el dibujo: la leyenda de la caja repite un vértice de la propia marca. */
      const cunas = [...caja.querySelectorAll(".arana-golpe")];
      const svg = cunas.length ? cunas[0].ownerSVGElement : null;
      const vert = svg ? [...svg.querySelectorAll(".arana-propia .arana-vertice")] : [];
      if (!cunas.length || vert.length !== cunas.length) return [];
      const c = centroDe(svg);
      const dist = vert.map((v) => { const p = centroDe(v); return Math.hypot(p.x - c.x, p.y - c.y); });
      const max = dist.indexOf(Math.max(...dist)), min = dist.indexOf(Math.min(...dist));
      return [...new Set([max, min])].map((k) => ({ punto: vert[k], disparar: cunas[k] }));
    }
    if (tipo === "franja") return objetivosDeLaFranja(caja);
    if (tipo === "barras") {
      const filas = [...caja.children].filter((n) => !n.classList.contains("franja-globo"));
      const val = filas.map((f) => {
        const t = [...f.querySelectorAll("span, b")].map((s) => s.textContent.trim()).reverse().find((s) => /^[+−-]?\d/.test(s));
        return t ? parseFloat(t.replace("−", "-").replace(/\./g, "").replace(",", ".")) : null;
      });
      const con = val.map((v, k) => [v, k]).filter(([v]) => v !== null && Number.isFinite(v));
      if (!con.length) return filas.slice(0, 2).map((f) => ({ punto: f, disparar: f }));
      const max = con.reduce((a, b) => (b[0] > a[0] ? b : a))[1], min = con.reduce((a, b) => (b[0] < a[0] ? b : a))[1];
      return [...new Set([max, min])].map((k) => ({ punto: filas[k].querySelector(".pista, .barra, [class*='barra']") || filas[k], disparar: filas[k] }));
    }
    if (tipo === "carrusel") return objetivosDelCarrusel(caja);
    return [];
  }

  function objetivosDeLaFranja(caja) {
    const demo = caja._demo || null;
    /* Cada vuelta parte con la marca de la ficha al centro de la pista. */
    if (demo && demo.centrar) demo.centrar();
    const pista = caja.querySelector(".franja-pista");
    const vent = pista ? pista.getBoundingClientRect() : null;
    /* Solo los anillos que se ven: la franja puede estar acercada y recorrerse de lado. */
    const hits = [...caja.querySelectorAll("circle.hit")]
      .filter((h) => { const x = centroDe(h).x; return !vent || (x > vent.left + 10 && x < vent.right - 10); });
    if (!hits.length) return [];
    const yo = caja.querySelector("circle.yo");
    const xYo = yo ? centroDe(yo).x : null;
    const r0 = caja.getBoundingClientRect();
    /* La frase va hacia el lado con más espacio. */
    const lado = (x) => (x > r0.left + r0.width / 2 ? "izq" : "der");
    const out = [];
    /* Un vecino de la marca de la ficha (esa ya lleva su nombre sobre el punto): el
     * siguiente a su derecha o, si no hay, el anterior. */
    const otros = hits.filter((h) => xYo === null || Math.abs(centroDe(h).x - xYo) > 6)
      .sort((a, b) => centroDe(a).x - centroDe(b).x);
    const ant = xYo === null ? otros[0] : otros.filter((h) => centroDe(h).x < xYo).pop();
    const sig = xYo === null ? otros[otros.length - 1] : otros.find((h) => centroDe(h).x > xYo);
    const vecino = sig || ant;
    if (vecino) out.push({ punto: vecino, disparar: vecino, texto: "Toca un punto para ver su marca", lado: lado(centroDe(vecino).x) });
    /* La pista va y vuelve sin perder de vista la marca de la ficha y termina donde
     * partió. Solo se acerca si aún no se puede recorrer. */
    if (demo && demo.pos && demo.fijar && pista) {
      const amplitud = (dir) => {
        const r = pista.getBoundingClientRect(), w = r.width, sl = pista.scrollLeft;
        const tope = Math.max(0, pista.scrollWidth - pista.clientWidth);
        const bx = yo ? centroDe(yo).x - r.left : w / 2;
        return Math.max(0, Math.min(w * 0.35, dir > 0 ? tope - sl : sl, dir > 0 ? bx - MARGEN_VAIVEN : w - bx - MARGEN_VAIVEN));
      };
      const haciaDer = amplitud(1) >= amplitud(-1);
      /* El cursor arrastra entre el 38 % y el 62 % del ancho: la frase no se corta. */
      const xEn = (fr) => { const r = pista.getBoundingClientRect(); return { x: r.left + r.width * fr, y: r.top + r.height * 0.3 }; };
      const desde = haciaDer ? 0.62 : 0.38, hasta = haciaDer ? 0.38 : 0.62;
      out.push({ punto: pista, xy: () => xEn(desde), texto: "Desliza de lado", lado: haciaDer ? "der" : "izq", espera: 2600,
        accion: (h) => {
          if (pista.scrollWidth <= pista.clientWidth + 2 && demo.zoom) demo.zoom(1.8);
          const dir = haciaDer ? 1 : -1, amp = amplitud(dir), inicio = demo.pos();
          h.animar(VAIVEN_MS, (t) => {
            const s = Math.sin(Math.PI * t);
            const a = xEn(desde), b = xEn(hasta);
            h.poner(a.x + (b.x - a.x) * s, a.y);
            demo.fijar(t < 1 ? inicio + dir * amp * s : inicio);
          });
        } });
    }
    return out;
  }

  function objetivosDelCarrusel(caja) {
    const sub = subDelCarrusel(caja);
    const barra = sub && [...sub.children].find((n) => n.classList.contains("apilada"));
    const ctl = sub && [...sub.children].find((n) => n.classList.contains("cg-carrusel"));
    const ts = barra ? [...barra.querySelectorAll(":scope > i[data-tipo]")] : [];
    /* Sin carrusel a la vista o con un tipo ya elegido, no hay nada que mostrar. */
    if (ts.length < 2 || !ctl || !ctl.getClientRects().length || !sub._carMostrar || barra.classList.contains("filtrando")) return [];
    const mostrar = (k) => () => sub._carMostrar(k);
    /* Toca el primer tipo y lo toca otra vez para volver a «Todas las fuentes». Es una
     * vista previa: los sitios de abajo no cambian. En escritorio se dice «clic». */
    if (telefono()) return [
      { punto: ts[0], texto: "Toca un color para filtrar", espera: 2400, antes: mostrar(-1), accion: mostrar(0) },
      { punto: ts[0], texto: "Tócalo otra vez para ver todas", espera: 1800, accion: mostrar(-1) },
    ];
    return [
      { punto: ts[0], texto: "Haz clic en un color para filtrar", espera: 2400, antes: mostrar(-1), accion: mostrar(0) },
      { punto: ts[0], texto: "Otro clic para ver todas", espera: 1800, accion: mostrar(-1) },
    ];
  }

  const evento = (tipo) => (typeof PointerEvent === "function" ? new PointerEvent(tipo, { bubbles: false }) : new Event(tipo));

  /* Deshace lo que un grupo de mutaciones cambió, de la última a la primera. */
  function deshacer(registros) {
    for (let i = registros.length - 1; i >= 0; i--) {
      const r = registros[i];
      if (r.type === "attributes") {
        if (r.oldValue === null) { if (r.attributeNamespace) r.target.removeAttributeNS(r.attributeNamespace, r.attributeName); else r.target.removeAttribute(r.attributeName); }
        else if (r.attributeNamespace) r.target.setAttributeNS(r.attributeNamespace, r.attributeName, r.oldValue);
        else r.target.setAttribute(r.attributeName, r.oldValue);
      } else if (r.type === "characterData") {
        r.target.data = r.oldValue;
      } else if (r.type === "childList") {
        r.addedNodes.forEach((n) => { if (n.parentNode === r.target) r.target.removeChild(n); });
        r.removedNodes.forEach((n) => { r.target.insertBefore(n, r.nextSibling && r.nextSibling.parentNode === r.target ? r.nextSibling : null); });
      }
    }
  }

  function tutorial(pista, caja) {
    const cursor = document.createElement("span");
    cursor.className = "tuto-cursor";
    const anillo = document.createElement("span");
    anillo.className = "tuto-anillo";
    const flecha = iconoCursor();
    const txt = document.createElement("span");
    txt.className = "tuto-txt";
    txt.style.display = "none";
    cursor.append(anillo, flecha, txt);
    laCapa().append(cursor);

    let vivo = true, paso = 0, reloj = 0, visible = false, corriendo = false, espera = 0;
    let actual = null, observador = null, huella = [], modificada = false;
    let pos = null, objetivoActual = null, viaje = null;
    const cuadros = new Set();      // animaciones de cuadro en curso: id de requestAnimationFrame
    const animaciones = new Set();  // sus cancelaciones

    /* Una animación cuadro a cuadro: sin CSS, para no dejar transiciones sueltas. */
    const animar = (ms, paso_, fin) => {
      const t0 = performance.now();
      let id = 0;
      const quitar = () => { cuadros.delete(id); animaciones.delete(cancelar); };
      const cancelar = () => { cancelAnimationFrame(id); quitar(); };
      const tick = (ahora) => {
        cuadros.delete(id);
        const t = Math.min(1, (ahora - t0) / ms);
        paso_(t);
        if (t < 1) { id = requestAnimationFrame(tick); cuadros.add(id); }
        else { animaciones.delete(cancelar); if (fin) fin(); }
      };
      id = requestAnimationFrame(tick); cuadros.add(id);
      animaciones.add(cancelar);
      return cancelar;
    };
    const cancelarAnimaciones = () => { [...animaciones].forEach((c) => c()); };
    const yo = {};
    const soltarTurno = () => { if (turno === yo) turno = null; };
    const latir = () => { if (turno === yo) pulso = performance.now(); };
    /* Perdió el turno a mitad de vuelta (se le venció): deja el gráfico como estaba y espera. */
    const perdio = () => {
      soltar(); ocultar(); decir(null); reponer(); paso = 0;
      corriendo = true; reloj = setTimeout(ir, TURNO_MS);
    };
    const dejarFila = () => { const i = fila.indexOf(yo); if (i >= 0) fila.splice(i, 1); };
    const poner = (x, y) => { pos = { x, y }; cursor.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`; };
    const opacidad = (de, a, ms) => animar(ms, (t) => { cursor.style.opacity = String(de + (a - de) * t); });
    /* Al ocultarse deja de seguir a su punto: si no, el scroll cortaba el desvanecimiento y
     * el cursor quedaba quieto a la vista. */
    const ocultar = () => { objetivoActual = null; opacidad(Number(cursor.style.opacity) || 0, 0, 400); };
    /* Para quien le quita el turno vencido: cierra su globo y oculta su cursor. */
    yo.ocultar = () => { cancelarAnimaciones(); soltar(); ocultar(); decir(null); };
    const decir = (o) => {
      txt.textContent = (o && o.texto) || "";
      txt.dataset.lado = (o && o.lado) || "der";
      txt.style.display = o && o.texto ? "" : "none";
    };
    /* Lo que el tutorial movió (zoom, deslizamiento, tipo a la vista) vuelve a como estaba. */
    const reponer = () => {
      const d = demoDe(pista.tipo, caja);
      if (modificada && d && d.reponer) d.reponer();
      modificada = false;
    };

    const mover = (o) => {
      const q = o.xy ? o.xy() : centroDe(o.punto);
      objetivoActual = o.xy ? null : o.punto;
      if (!pos) { const c = centroDe(caja); poner(c.x, c.y); opacidad(0, 1, 400); }
      else opacidad(Number(cursor.style.opacity) || 0, 1, 400);
      const x0 = pos.x, y0 = pos.y;
      viaje = animar(VIAJE_MS, (t) => { const e = suave(t); poner(x0 + (q.x - x0) * e, y0 + (q.y - y0) * e); });
    };
    const toque = () => {
      animar(TOQUE_MS, (t) => { anillo.style.opacity = String(1 - t); anillo.style.transform = `scale(${0.5 + 1.5 * t})`; });
      animar(300, (t) => { flecha.style.transform = `scale(${1 - 0.14 * Math.sin(Math.PI * t)})`; });
    };

    /* Toca: abre el globo del punto con su propio evento y apunta lo que el gráfico
     * cambia; o hace lo que el paso muestra (deslizar, cambiar de tipo). */
    const tocar = (o) => {
      if (o.toque !== false) toque();
      soltar();
      if (o.accion) { o.accion({ animar, poner }); modificada = true; }
      if (!o.disparar || !o.disparar.isConnected) return;
      huella = [];
      observador = new MutationObserver((r) => { huella.push(...r); });
      observador.observe(caja, { subtree: true, childList: true, attributes: true, attributeOldValue: true, characterData: true, characterDataOldValue: true });
      actual = o.disparar;
      actual.dispatchEvent(evento("pointerenter"));
    };
    /* Cierra el globo y deja el gráfico como estaba. */
    function soltar() {
      if (!actual) return;
      actual.dispatchEvent(evento("pointerleave"));
      actual = null;
      if (observador) {
        huella.push(...observador.takeRecords());
        observador.disconnect();
        observador = null;
        deshacer(huella);
        huella = [];
      }
    }

    const ir = () => {
      corriendo = false;
      if (!vivo) return;
      if (!caja.isConnected) { parar("desconectada"); return; }
      if (!visible) { ocultar(); return; }
      const obj = objetivosDe(pista.tipo, caja);
      /* Sin puntos que tocar (p. ej. el carrusel con un tipo elegido): suelta el turno y,
       * cuando vuelva a tenerlos, parte desde el primer paso. */
      if (!obj.length) {
        if (turno === yo) { soltarTurno(); ocultar(); decir(null); reponer(); paso = 0; }
        dejarFila();
        corriendo = true; reloj = setTimeout(ir, REINTENTO_MS); return;
      }
      if (paso % obj.length !== 0 && turno !== yo) { perdio(); return; }
      if (paso % obj.length === 0) {
        /* Red de seguridad: el dueño dejó de dar pulso; se le quita el turno y su cursor. */
        if (turno && turno !== yo && performance.now() - pulso > VENCE_MS) { turno.ocultar(); turno = null; }
        const libre = !turno && (!fila.length || fila[0] === yo);
        if (turno !== yo && !libre) {
          if (!fila.includes(yo)) fila.push(yo);
          if (Number(cursor.style.opacity)) ocultar(); decir(null); corriendo = true; reloj = setTimeout(ir, TURNO_MS); return;
        }
        turno = yo; dejarFila();
      }
      latir();
      const o = obj[paso % obj.length];
      paso++;
      const fin = paso % obj.length === 0;
      if (o.antes) { o.antes(); modificada = true; }
      decir(o);
      mover(o);
      corriendo = true;
      reloj = setTimeout(() => {
        if (!vivo) return;
        if (turno !== yo) { perdio(); return; }
        latir();
        tocar(o);
        reloj = setTimeout(() => {
          if (turno !== yo) { perdio(); return; }
          latir();
          soltar();
          if (!fin) { reloj = setTimeout(ir, ENTRE_MS); return; }
          ocultar(); decir(null); reponer(); soltarTurno();
          /* `unaVez`: se queda quieto hasta que el gráfico vuelva a entrar en pantalla. */
          if (pista.unaVez) { corriendo = false; paso = 0; }
          else reloj = setTimeout(ir, DESCANSO_MS);
        }, o.espera || GLOBO_MS);
      }, TOQUE_MS);
    };
    const arrancar = () => { if (vivo && visible && !corriendo) { corriendo = true; reloj = setTimeout(ir, ARRANQUE_MS); } };

    /* La persona usa el gráfico de verdad. Los eventos que dispara este mismo módulo
     * no son de confianza y no cuentan. */
    const vigia = (pista.vigia && pista.vigia(caja)) || caja;
    const escuchas = [];
    const escuchar = (nodo, tipo, f, opciones) => { nodo.addEventListener(tipo, f, opciones); escuchas.push([nodo, tipo, f, opciones]); };
    if (pista.corta) {
      escuchar(caja, "click", (e) => { if (e.isTrusted && pista.corta(e)) aprender(); });
    } else {
      /* El mouse quieto encima medio segundo. */
      escuchar(vigia, "pointerenter", (e) => { if (e.isTrusted) { clearTimeout(espera); espera = setTimeout(() => aprender(), ESPERA_PARAR_MS); } });
      escuchar(vigia, "pointerleave", (e) => { if (e.isTrusted) clearTimeout(espera); });
      /* Cualquier gesto sobre la caja lo corta al instante. Un pointermove del mouse sin
       * desplazamiento es el que el navegador emite al hacer scroll: ese no cuenta. */
      escuchar(caja, "pointermove", (e) => { if (e.isTrusted && (e.pointerType !== "mouse" || e.movementX || e.movementY)) aprender(); });
      for (const tipo of ["pointerdown", "touchstart", "keydown"]) {
        escuchar(caja, tipo, (e) => { if (e.isTrusted) aprender(); }, { passive: true });
      }
    }
    /* Quien usó este gráfico aprendió a usar todos los de su tipo. */
    function aprender() { if (vivo) aprendio(pista.tipo, caja); }

    let io = null;
    if (typeof IntersectionObserver === "function") {
      io = new IntersectionObserver((en) => {
        /* Un lote puede traer varias entradas del mismo gráfico (entró y salió entre dos
         * entregas): vale la última. Darlo por visible estando fuera retenía el turno. */
        visible = en[en.length - 1].isIntersecting;
        if (!vivo) return;
        if (visible) arrancar();
        else {
          clearTimeout(reloj); corriendo = false; cancelarAnimaciones(); soltar(); ocultar(); decir(null);
          /* Fuera de pantalla suelta el turno y, al volver, parte de nuevo desde el primer paso. */
          if (turno === yo) { soltarTurno(); reponer(); paso = 0; }
          dejarFila();
          if (pista.unaVez) { reponer(); paso = 0; }
        }
      }, { threshold: 0.4 });
      io.observe(vigia);
    } else { visible = true; arrancar(); }

    /* `motivo === "en uso"`: la persona está tocando ESTE gráfico. No se repone lo que
     * movió el tutorial: hacerlo entre el pointerdown y el click movía la franja bajo
     * el dedo y el zoom no respondía. */
    function parar(motivo) {
      if (!vivo) return;
      vivo = false;
      clearTimeout(reloj); clearTimeout(espera);
      cancelarAnimaciones();
      soltar();
      soltarTurno(); dejarFila();
      if (motivo !== "en uso") reponer();
      if (io) io.disconnect();
      escuchas.forEach(([n, t, f, op]) => n.removeEventListener(t, f, op));
      cursor.remove();
      activos.delete(caja);
      // Si paró por la comparación o por el movimiento reducido, vuelve cuando se pueda.
      if (motivo === "comparando" || motivo === "reducido") registradas.delete(caja);
      if (!activos.size) alquitar();
    }

    /* Con scroll, el cursor sigue al punto que está tocando. */
    const seguir = () => {
      if (!vivo || !objetivoActual || !objetivoActual.isConnected || !pos) return;
      if (Number(cursor.style.opacity) === 0) return;
      const q = centroDe(objetivoActual);
      /* Corta solo el viaje: cortar la aparición dejaba el cursor tenue todo el paso. */
      if (Math.hypot(q.x - pos.x, q.y - pos.y) > 2) { if (viaje) viaje(); poner(q.x, q.y); }
    };
    return { parar, seguir, tipo: pista.tipo, vivo: () => vivo };
  }

  /* La persona aprendió un tipo de gráfico: se apaga en todas sus tarjetas y no vuelve
   * hasta 24 horas después. `enUso`: la caja que está tocando, que se deja como está (`true`:
   * todas). */
  function aprendio(tipo, enUso) {
    aprendidos.add(tipo);
    guardarMarca(tipo);
    for (const [caja, t] of [...activos]) {
      if (t.tipo === tipo) t.parar(enUso === true || caja === enUso ? "en uso" : "aprendido");
    }
  }

  /* ── Lo que engancha el tutorial al DOM ya pintado ── */
  let observadorVista = null, pendiente = 0, escuchaScroll = false;
  const alScroll = () => { activos.forEach((t) => t.seguir()); };
  const alquitar = () => {
    if (escuchaScroll) { window.removeEventListener("scroll", alScroll, true); escuchaScroll = false; }
  };
  /* El zoom o la pista de una franja se usaron (`detail`: su caja). */
  const alUsarFranja = (e) => aprendio("franja", (e && e.detail) || true);

  function barrer() {
    pendiente = 0;
    const vista = document.getElementById("vista");
    if (!vista) return;
    const sin = reducido();
    for (const [caja, t] of [...activos]) {
      if (!caja.isConnected) t.parar("desconectada");
      else if (sin) t.parar("reducido");
      else if (comparando(caja)) t.parar("comparando");
    }
    if (sin) return;
    for (const p of PISTAS) {
      /* Ya aprendido (recientemente o en esta visita): ni un gráfico redibujado ni otra ficha lo muestran. */
      if (aprendidos.has(p.tipo)) continue;
      for (const caja of vista.querySelectorAll(`.ficha ${p.sel}`)) {
        if (registradas.has(caja) || comparando(caja)) continue;
        registradas.add(caja);
        activos.set(caja, tutorial(p, caja));
        if (!escuchaScroll) { window.addEventListener("scroll", alScroll, { capture: true, passive: true }); escuchaScroll = true; }
      }
    }
  }
  const pedirBarrido = () => { if (!pendiente) pendiente = requestAnimationFrame(barrer); };

  function vigilar() {
    const vista = document.getElementById("vista");
    if (!vista) return;
    observadorVista = new MutationObserver(pedirBarrido);
    observadorVista.observe(vista, { childList: true, subtree: true });
    if (window.matchMedia) {
      const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
      if (mq.addEventListener) mq.addEventListener("change", barrer);
    }
    document.addEventListener("cg-franja-uso", alUsarFranja);
    window.addEventListener("pagehide", () => {
      if (observadorVista) observadorVista.disconnect();
      document.removeEventListener("cg-franja-uso", alUsarFranja);
      activos.forEach((t) => t.parar("pagina"));
    });
    barrer();
  }

  /* Para mirar desde fuera cuántos tutoriales corren. */
  window.tutorialCursor = { activos: () => activos.size };

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", vigilar);
  else vigilar();
})();
