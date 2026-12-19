/* Precarga: el punto que muta en los logos de las IA (la misma del manifiesto).
 * Se muestra al centro de la página mientras la vista espera datos: cuenta los
 * pedidos a /api (envuelve `window.fetch`, que lleva el token) y se retira
 * cuando no queda ninguno o la vista ya tiene contenido. Mientras se ve el
 * login no tapa nada. Al retirarse emite `precarga-fuera` en `document`.
 * También anima el punto del logo de la cabecera (`puntoVivo`). */
(function () {
  /* Los logos de las IA (los usan la precarga y el punto del logo). */
  const LOGOS_IA = [
    { n: 'ChatGPT', svg: '<g fill="none" stroke="#0d0d0d" stroke-width="6.5">' + [0, 60, 120, 180, 240, 300].map(a => '<rect x="38" y="14" width="24" height="46" rx="12" transform="rotate(' + a + ' 50 50)"/>').join('') + '</g>' },
    { n: 'Claude', svg: '<g stroke="#D97757" stroke-linecap="round" stroke-width="8">' + [0, 30, 60, 90, 120, 150, 180, 210, 240, 270, 300, 330].map((a, i) => '<line x1="50" y1="50" x2="50" y2="' + [10, 16, 12, 18, 9, 15, 13, 17, 10, 16, 12, 18][i] + '" transform="rotate(' + a + ' 50 50)"/>').join('') + '</g>' },
    { n: 'Gemini', svg: '<defs><linearGradient id="g" x1="0" y1="1" x2="1" y2="0"><stop offset="0" stop-color="#1c7df1"/><stop offset=".55" stop-color="#6f8cf2"/><stop offset="1" stop-color="#c26fd8"/></linearGradient></defs><path d="M50 6 C52 32 68 48 94 50 C68 52 52 68 50 94 C48 68 32 52 6 50 C32 48 48 32 50 6 Z" fill="url(#g)"/>' },
    { n: 'Google AI Mode', svg: '<g fill="none" stroke-width="10" stroke-linecap="butt"><path d="M44 16 A28 28 0 0 1 72 44" stroke="#EA4335"/><path d="M72 44 A28 28 0 0 1 44 72" stroke="#4285F4"/><path d="M44 72 A28 28 0 0 1 16 44" stroke="#34A853"/><path d="M16 44 A28 28 0 0 1 44 16" stroke="#FBBC05"/><line x1="65" y1="65" x2="88" y2="88" stroke="#4285F4" stroke-linecap="round"/></g><path d="M44 31 C45 40 48 43 57 44 C48 45 45 48 44 57 C43 48 40 45 31 44 C40 43 43 40 44 31 Z" fill="#4285F4"/>' },
    { n: 'Perplexity', svg: '<g fill="none" stroke="#20808D" stroke-width="6" stroke-linejoin="round" stroke-linecap="round"><path d="M50 6 V94"/><path d="M20 22 L50 44 L80 22 V44 H20 V22 Z"/><path d="M20 44 V74 L50 52 L80 74 V44"/><path d="M50 44 L20 44 M50 44 L80 44"/></g>' },
    { n: 'Copilot', svg: '<defs><linearGradient id="a" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#0f6cbd"/><stop offset=".6" stop-color="#2cb0d8"/><stop offset="1" stop-color="#4fd18b"/></linearGradient><linearGradient id="b" x1="1" y1="1" x2="0" y2="0"><stop offset="0" stop-color="#f4a43b"/><stop offset=".55" stop-color="#ec5f86"/><stop offset="1" stop-color="#b04fd6"/></linearGradient></defs><path d="M30 12 H58 C64 12 67 15 65 21 L48 78 C46 85 42 88 35 88 H18 C11 88 9 84 11 78 L24 22 C26 15 28 12 30 12 Z" fill="url(#a)"/><path d="M70 88 H42 C36 88 33 85 35 79 L52 22 C54 15 58 12 65 12 H82 C89 12 91 16 89 22 L76 78 C74 85 72 88 70 88 Z" fill="url(#b)" opacity=".92"/>' }
  ];
  function iniciarPrecarga(cv) {
    const S = 220, dpr = Math.min(2, window.devicePixelRatio || 1);
    cv.width = S * dpr; cv.height = S * dpr;
    const ctx = cv.getContext('2d');
    const label = null;
    const N = 1100, DOT = '#6b6b6b';
    const L = LOGOS_IA;
    const W = 200;
    const sample = (svg) => new Promise((res) => {
      const img = new Image();
      img.onload = () => {
        const c = document.createElement('canvas'); c.width = c.height = W;
        const x = c.getContext('2d'); x.drawImage(img, 0, 0, W, W);
        const d = x.getImageData(0, 0, W, W).data, pts = [];
        for (let y = 0; y < W; y += 2) for (let xx = 0; xx < W; xx += 2) {
          const i = (y * W + xx) * 4;
          if (d[i + 3] > 140) pts.push([xx / W, y / W, 'rgb(' + d[i] + ',' + d[i + 1] + ',' + d[i + 2] + ')']);
        }
        for (let i = pts.length - 1; i > 0; i--) { const j = (Math.random() * (i + 1)) | 0; const t = pts[i]; pts[i] = pts[j]; pts[j] = t; }
        const out = [];
        for (let i = 0; i < N; i++) out.push(pts.length ? pts[i % pts.length] : [0.5, 0.5, DOT]);
        res(out);
      };
      img.onerror = () => res(null);
      img.src = 'data:image/svg+xml;charset=utf-8,' + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="' + W + '" height="' + W + '">' + svg + '</svg>');
    });
    const dot = [];
    for (let i = 0; i < N; i++) { const a = Math.random() * Math.PI * 2, r = Math.sqrt(Math.random()) * 0.075; dot.push([0.5 + Math.cos(a) * r, 0.5 + Math.sin(a) * r, DOT]); }
    const P = dot.map((d, i) => ({ x: d[0], y: d[1], c: d[2], fx: d[0], fy: d[1], fc: d[2], tx: d[0], ty: d[1], tc: d[2], dl: Math.random(), sw: (Math.random() - 0.5), ph: Math.random() * 6.283, w1: 0.6 + Math.random() * 1.4, w2: 0.6 + Math.random() * 1.4, am: 0.5 + Math.random() }));
    const lerpC = (a, b, t) => {
      const pa = a.match(/\d+/g) || [178, 136, 185], pb = b.match(/\d+/g) || [178, 136, 185];
      return 'rgb(' + [0, 1, 2].map(k => Math.round(+pa[k] + (+pb[k] - +pa[k]) * t)).join(',') + ')';
    };
    const hexRgb = (h) => 'rgb(' + parseInt(h.slice(1, 3), 16) + ',' + parseInt(h.slice(3, 5), 16) + ',' + parseInt(h.slice(5, 7), 16) + ')';
    P.forEach(p => { p.c = p.fc = p.tc = hexRgb(DOT); });
    dot.forEach(d => { d[2] = hexRgb(DOT); });
    let targets = null, stop = false, raf = 0;
    const ease = (t) => t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2;
    const setLabel = (txt) => { if (!label) return; label.classList.add('pl-off'); setTimeout(() => { if (txt) { label.textContent = txt; label.classList.remove('pl-off'); } }, 320); };
    const go = (to, now, dur) => {
      P.forEach((p, i) => { p.fx = p.x; p.fy = p.y; p.fc = p.c; p.tx = to[i][0]; p.ty = to[i][1]; p.tc = to[i][2]; });
      phase = { t0: now, dur };
    };
    let phase = null, step = -1, nextAt = 0, idx = 0;
    // timeline: dot (pulse) -> logo (hold) -> dot -> next logo
    const MORPH_OUT = 480, HOLD = 340, MORPH_IN = 380, DOT_HOLD = 60;
    const tick = (now) => {
      if (stop) return;
      if (!cv.isConnected) { stop = true; return; }
      if (targets && now >= nextAt) {
        step++;
        if (step % 2 === 0) { go(targets[idx], now, MORPH_OUT); nextAt = now + MORPH_OUT + HOLD;  }
        else { go(dot, now, MORPH_IN); nextAt = now + MORPH_IN + DOT_HOLD;  idx = (idx + 1) % L.length; }
      }
      ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, cv.width, cv.height);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      const toLogo = step % 2 === 0;
      let pulse = 1;
      if (!toLogo || step < 0) { const k = phase ? Math.max(0, (now - phase.t0 - phase.dur) / DOT_HOLD) : (now % 1400) / 1400; pulse = 1 + 0.08 * Math.sin(Math.min(1, k) * Math.PI); }
      for (let i = 0; i < N; i++) {
        const p = P[i];
        if (phase) {
          const span = 0.55, raw = (now - phase.t0) / phase.dur;
          const local = Math.min(1, Math.max(0, (raw - p.dl * (1 - span)) / span));
          const e = ease(local);
          const mx = (p.fx + p.tx) / 2, my = (p.fy + p.ty) / 2;
          const dx = p.tx - p.fx, dy = p.ty - p.fy;
          const arc = Math.sin(e * Math.PI) * (0.18 + 0.25 * Math.abs(p.sw)) * Math.sign(p.sw || 1);
          let x = p.fx + dx * e - dy * arc, y = p.fy + dy * e + dx * arc;
          const ang = (1 - Math.abs(1 - 2 * e)) * 1.1 * p.sw;
          const cx = x - 0.5, cy = y - 0.5;
          x = 0.5 + cx * Math.cos(ang) - cy * Math.sin(ang); y = 0.5 + cx * Math.sin(ang) + cy * Math.cos(ang);
          p.x = x; p.y = y;
          p.c = local >= 1 ? p.tc : lerpC(p.fc, p.tc, Math.min(1, e * 1.25));
          void mx; void my;
        }
        let x = p.x, y = p.y;
        if (pulse !== 1) { x = 0.5 + (x - 0.5) * pulse; y = 0.5 + (y - 0.5) * pulse; }
        const ts = now / 1000, inDot = !toLogo || step < 0;
        const A = (inDot ? 0.012 : 0.009) * p.am;
        const swirl = Math.sin(ts * 0.9 + p.ph) * 0.35;
        const ox = (Math.sin(ts * p.w1 * 2.2 + p.ph) + swirl * Math.cos(ts * 1.7 + i)) * A;
        const oy = (Math.cos(ts * p.w2 * 2.2 + p.ph * 1.3) + swirl * Math.sin(ts * 1.3 + i)) * A;
        ctx.fillStyle = p.c;
        ctx.beginPath(); ctx.arc(10 + (x + ox) * 200, 10 + (y + oy) * 200, 1.9, 0, Math.PI * 2); ctx.fill();
      }
      raf = requestAnimationFrame(tick);
    };
    Promise.all(L.map(l => sample(l.svg))).then((r) => {
      if (stop) return;
      targets = r.map(t => t || dot);
      nextAt = performance.now() + 120;
    });
    raf = requestAnimationFrame(tick);
    return () => { stop = true; cancelAnimationFrame(raf); };
  }

  var MOSTRAR_TRAS = 140, RETIRAR_TRAS = 120, ARRANQUE_MAX = 2500;
  var pendientes = 0, arranque = true, tMostrar = 0, tRetirar = 0, visible = false, parar = null, root = null, cv = null;

  var css = document.createElement("style");
  css.textContent =
    "#precarga{position:fixed;inset:0;z-index:2147483000;display:grid;place-items:center;opacity:0;visibility:hidden;" +
    "pointer-events:none;transition:opacity .25s ease,visibility 0s linear .25s;" +
    "background:color-mix(in srgb,var(--papel,#fff) 90%,transparent)}" +
    "#precarga.on{opacity:1;visibility:visible;transition:opacity .25s ease}" +
    "#precarga canvas{width:220px;height:220px;display:block}" +
    "@media (prefers-reduced-motion:reduce){#precarga{transition:none}}";
  document.head.appendChild(css);

  function montar() {
    if (root || !document.body) return;
    root = document.createElement("div");
    root.id = "precarga";
    root.setAttribute("role", "status");
    root.setAttribute("aria-live", "polite");
    cv = document.createElement("canvas");
    cv.setAttribute("role", "img");
    cv.setAttribute("aria-label", "Cargando");
    root.appendChild(cv);
    document.body.appendChild(root);
  }
  function mostrar() {
    montar();
    if (visible || !root) return;
    visible = true;
    if (!parar) parar = iniciarPrecarga(cv);
    /* vuelve de `display: none` (ver `retirar`) y se fuerza un cuadro para que el fundido de entrada corra */
    root.style.display = "";
    void root.offsetWidth;
    root.classList.add("on");
  }
  function retirar() {
    if (!visible) return;
    visible = false;
    root.classList.remove("on");
    /* aviso para quien espera a que la página se vea (la entrada de las cifras de la portada) */
    document.dispatchEvent(new Event("precarga-fuera"));
    /* Terminado el fundido, se saca del todo (`display: none`): si el navegador se saltó el último cuadro del fundido (pasó
     * al redimensionar la ventana del visor), la precarga ya no queda pintada encima, quieta, hasta el siguiente scroll. */
    setTimeout(function () { if (!visible) { if (parar) { parar(); parar = null; } root.style.display = "none"; } }, 320);
  }
  /* La precarga tapa solo mientras la vista sigue en su «Cargando…» (o vacía al arrancar).
   * Apenas hay contenido para navegar se retira, aunque queden pedidos secundarios
   * (veredicto, fuentes, la grilla precargada…) que se completan por detrás. */
  function espera() {
    /* Con el login a la vista no hay datos que esperar: la precarga no lo tapa. */
    var login = document.getElementById("login");
    if (login && !login.hidden) return false;
    var v = document.getElementById("vista");
    if (!v) return pendientes > 0 || arranque;
    if (v.querySelector(".cargando, [aria-busy=\"true\"]")) return true;
    return arranque && !v.firstElementChild;
  }
  function revisar() {
    var v = document.getElementById("vista");
    if (v && v.firstElementChild && !v.querySelector(".cargando")) arranque = false;
    if ((pendientes > 0 || arranque) && espera()) {
      clearTimeout(tRetirar);
      if (!visible) { clearTimeout(tMostrar); tMostrar = setTimeout(function () { if ((pendientes > 0 || arranque) && espera()) mostrar(); }, arranque && !pendientes ? 0 : MOSTRAR_TRAS); }
    } else {
      clearTimeout(tMostrar);
      if (visible) {
        /* un respiro corto entre pedidos seguidos evita que la precarga parpadee */
        clearTimeout(tRetirar);
        tRetirar = setTimeout(function () { if (!((pendientes > 0 || arranque) && espera())) retirar(); }, RETIRAR_TRAS);
      }
    }
  }
  /* el contenido de la vista cambia sin pedidos de por medio: se revisa en cada cambio */
  var rafRev = 0;
  var vigilarDocumento = function () {
    new MutationObserver(function () {
      if (rafRev) return;
      rafRev = requestAnimationFrame(function () { rafRev = 0; revisar(); });
    }).observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden", "aria-busy"] });
  };
  if (document.body) vigilarDocumento(); else document.addEventListener("DOMContentLoaded", vigilarDocumento);
  function contar(p) {
    pendientes++; revisar();
    var fin = function () { pendientes = Math.max(0, pendientes - 1); arranque = false; revisar(); };
    return Promise.resolve(p).then(function (r) { fin(); return r; }, function (e) { fin(); throw e; });
  }

  var f0 = window.fetch;
  if (typeof f0 === "function") {
    window.fetch = function (u) {
      var url = typeof u === "string" ? u : (u && u.url) || "";
      /* `/api/…` en la raíz o bajo el prefijo de una medición (`/m/2026-11/api/…`). */
      return /^(https?:\/\/[^/]+)?\/(?:[^?#]*\/)?api\//.test(url) ? contar(f0.apply(this, arguments)) : f0.apply(this, arguments);
    };
  }
  /* la carga inicial: se muestra desde el primer momento y se libera con el primer pedido terminado */
  setTimeout(function () { arranque = false; revisar(); }, ARRANQUE_MAX);
  revisar();
  window.precarga = { mostrar: function () { pendientes++; revisar(); }, ocultar: function () { pendientes = Math.max(0, pendientes - 1); revisar(); },
    /* true mientras tapa la página (o está por taparla al arrancar) */
    visible: function () { return visible || ((pendientes > 0 || arranque) && espera()); } };
  /* Punto del logo «Según la IA» en la cabecera: una versión mínima de la precarga, en un solo tono (#6b6b6b), con la
   * técnica de cuadrícula de píxeles (variante 2 de la prueba «Punto vivo»). El punto descansa unos segundos (con un latido
   * leve), se abre en una grilla de 7 × 7 cuadraditos que dibujan una IA en pixel art, la sostiene y se vuelve a juntar;
   * después, la siguiente IA. Los cuadraditos se ajustan a los píxeles reales de la pantalla, así se ven nítidos a 10–12 px.
   * La figura mide 1,2× el punto (deja casi el mismo aire que el punto quieto) y crece hacia la DERECHA desde el borde izquierdo del punto (así no pasa el margen de la
   * página), dentro del aire entre el punto y las letras. El canvas desborda el punto, centrado, sin mover el logo. Con «reducir movimiento» queda el punto quieto. */
  const PIXELES_IA = [
    /* ChatGPT */    ["..###..", ".#...#.", "#..#..#", "#.###.#", "#..#..#", ".#...#.", "..###.."],
    /* Claude */     ["#..#..#", ".#.#.#.", "..###..", "#######", "..###..", ".#.#.#.", "#..#..#"],
    /* Gemini */     ["...#...", "...#...", "..###..", "#######", "..###..", "...#...", "...#..."],
    /* Google */     [".###...", "#...#..", "#...#..", "#...#..", ".###...", "....##.", ".....##"],
    /* Perplexity */ ["#..#..#", "##.#.##", "#######", "#..#..#", "#######", "##.#.##", "#..#..#"],
    /* Copilot */    ["..##.##", "..##.##", ".##.##.", ".##.##.", "##.##..", "##.##..", "#..#..."],
  ];
  /* Puntos ya animados (no se usa un `data-*`: si la página clona la cabecera, la copia lo heredaría con un canvas en
   * blanco y quedaría quieta). */
  var PUNTOS_VIVOS = typeof WeakSet === "function" ? new WeakSet() : null;
  function puntoVivo(span) {
    if (!span || !PUNTOS_VIVOS || PUNTOS_VIVOS.has(span)) return;
    if (window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    PUNTOS_VIVOS.add(span);
    /* canvas copiado de otro punto (clon): fuera */
    span.querySelectorAll(".sia-punto-cv").forEach(function (c) { c.remove(); });
    var C = 32, COLOR = "#6b6b6b";
    var CICLO = [3400, 750, 1100, 620], TOTAL = CICLO[0] + CICLO[1] + CICLO[2] + CICLO[3];
    var cv = document.createElement("canvas");
    cv.className = "sia-punto-cv";
    cv.setAttribute("aria-hidden", "true");
    span.appendChild(cv);
    span.classList.add("vivo");
    var ctx = cv.getContext("2d"), base = performance.now();
    var ease = function (t) { return t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2; };
    var clamp = function (x) { return x < 0 ? 0 : x > 1 ? 1 : x; };
    var dibujar = function (now) {
      /* Si se quitó el canvas, el punto queda libre para volver a animarse en la próxima búsqueda. */
      if (!cv.isConnected) { PUNTOS_VIVOS.delete(span); span.classList.remove("vivo"); return; }
      /* Si la página le quitó la clase al punto (sin ella se ve el punto quieto debajo del lienzo), se repone. */
      if (!span.classList.contains("vivo")) span.classList.add("vivo");
      /* Medidas de diseño (`offsetWidth`: no cambian con un `transform` ni con el zoom; `getBoundingClientRect` sí,
       * y la figura salía de más y cortada) y escala real en pantalla, para que los cuadraditos caigan en píxeles
       * reales aunque el logo esté escalado. Oculto (ancho 0): se espera. */
      var lw = span.offsetWidth;
      if (!lw) { requestAnimationFrame(dibujar); return; }
      var dpr = Math.min(4, (window.devicePixelRatio || 1) * (span.getBoundingClientRect().width / lw || 1));
      var px = Math.round(C * dpr), M = px / 2;
      if (cv.width !== px) cv.width = cv.height = px;
      /* Fase según el tiempo: punto → sale → figura → vuelve. */
      /* El primer cuadro puede traer una hora anterior a `base`: sin el tope, la vuelta es −1 y no hay figura. */
      var ms = Math.max(0, now - base), vuelta = Math.floor(ms / TOTAL), t = ms - vuelta * TOTAL, f = 0;
      while (f < 3 && t >= CICLO[f]) { t -= CICLO[f]; f++; }
      t /= CICLO[f];
      var mapa = PIXELES_IA[vuelta % PIXELES_IA.length];
      var R = lw / 2, LADO = R * 2 * 1.2, CORRE = LADO / 2 - R;
      ctx.setTransform(1, 0, 0, 1, 0, 0); ctx.clearRect(0, 0, cv.width, cv.height);
      ctx.fillStyle = COLOR;
      /* El punto sólido: late en reposo, se encoge al abrirse y vuelve a llenarse al final del regreso. */
      var k = f === 0 ? 1 : f === 1 ? 1 - ease(clamp(t / 0.45)) : f === 2 ? 0 : ease(clamp((t - 0.55) / 0.45));
      var late = f === 0 ? 1 + 0.045 * Math.sin(now / 1000 * 2.4) : 1;
      ctx.setTransform(dpr, 0, 0, dpr, M, M);
      if (k > 0.01) { ctx.beginPath(); ctx.arc(0, 0, R * k * late, 0, 6.2832); ctx.fill(); }
      if (f > 0) {
        /* Cuadraditos en píxeles reales: celda entera, 1 px de separación si cabe; aparecen desde el centro hacia afuera. */
        ctx.setTransform(1, 0, 0, 1, Math.round(M), Math.round(M));
        var celda = Math.max(2, Math.round(LADO * dpr / 7)), hueco = celda >= 4 ? 1 : 0, lado = 7 * celda;
        var ox = Math.round(CORRE * dpr - lado / 2), oy = Math.round(-lado / 2), lleno = celda - hueco;
        for (var y = 0; y < 7; y++) for (var x = 0; x < 7; x++) {
          if (mapa[y][x] !== "#") continue;
          var d = Math.hypot(x - 3, y - 3) / 4.25, s;
          if (f === 2) s = 1;
          else if (f === 1) s = ease(clamp((t - 0.15 - d * 0.4) / 0.45));
          else s = 1 - ease(clamp((t - (1 - d) * 0.35) / 0.4));
          if (s <= 0) continue;
          var w = Math.max(1, Math.round(lleno * s));
          ctx.fillRect(ox + x * celda + Math.round((lleno - w) / 2), oy + y * celda + Math.round((lleno - w) / 2), w, w);
        }
      }
      requestAnimationFrame(dibujar);
    };
    requestAnimationFrame(dibujar);
  }
  /* La cabecera puede no existir aún cuando corre este script, o rehacerse después: se busca ahora, al cargar y en
   * cada cambio del documento (a lo más una vez por cuadro). */
  var buscarPuntos = function () { document.querySelectorAll(".sia-punto").forEach(puntoVivo); };
  buscarPuntos();
  document.addEventListener("DOMContentLoaded", buscarPuntos);
  window.addEventListener("load", buscarPuntos);
  var rafPunto = 0;
  new MutationObserver(function () {
    if (rafPunto) return;
    rafPunto = setTimeout(function () { rafPunto = 0; buscarPuntos(); }, 200);
  }).observe(document.documentElement, { childList: true, subtree: true });
})();
