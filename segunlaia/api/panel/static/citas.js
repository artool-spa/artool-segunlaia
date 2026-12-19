/* Las citas textuales de las IA, legibles: sin markdown ni escapes a la vista.
 *
 * Una cita es un tramo de la respuesta de una IA tal como la escribió: trae el
 * markdown de la respuesta (`**negrita**`, `*cursiva*`, `\(` escapados, enlaces,
 * viñetas) y, en Google AI Mode, las marcas `[Highlight start]` (o
 * `[Inicio del texto destacado]`) con que el proveedor delimita lo que Google destaca. Aquí se convierte en lo que el
 * lector debe ver. Es solo presentación: el texto guardado no cambia.
 *
 * Reglas, en este orden:
 *  1. Las marcas `[Highlight start]`/`[Highlight end]` y
 *     `[Inicio del texto destacado]`/`[Fin del texto destacado]`, con o sin
 *     barras, se quitan con el espacio que sobra («chilena [Highlight end] ,» →
 *     «chilena,»). También los índices sueltos `[0]` `[1]` que AI Mode deja.
 *  2. Un enlace `[texto](url)` deja solo el texto.
 *  3. Al inicio de cada línea se quitan el encabezado (`## `) y la viñeta
 *     (`- `, `* `, `+ `, `• `, `1. `).
 *  4. Una barra (o varias) delante de un signo de puntuación es un escape: queda
 *     el signo (`\(` → `(`, `\\[` → `[`, `\*` → un asterisco literal). Delante
 *     de otra cosa la barra se deja: es texto.
 *  5. `**x**` y `__x__` son negrita; `*x*` y `_x_`, cursiva. Un `_` dentro de una
 *     palabra (`brand_id`) no es cursiva. Un `*` rodeado de espacios («5 * 3») es
 *     un carácter y se deja.
 *  6. Un `*` sin pareja (la cita se cortó a la mitad: «**Lipigas es…») se
 *     quita: no quedan asteriscos huérfanos. Un `_` sin pareja se deja: los
 *     modelos no lo usan para enfatizar y sí aparece en nombres
 *     (`window.__init`, `mi_correo`).
 *  7. Si TODA la cita queda en negrita (o en cursiva), se le quita: es el
 *     énfasis de la respuesta, no de un tramo de la cita.
 *
 * **Seguridad.** El texto de una IA es dato no confiable. Nada de esto produce
 * HTML: `tramosDeCita` devuelve texto plano con banderas y `nodosDeCita` arma
 * nodos con `textContent`. Un `<img onerror>` dentro de `**…**` sale como texto
 * en negrita, nunca como imagen.
 *
 * Hay una copia exacta de este archivo en la otra aplicación interna que
 * muestra estas citas; `test_citas_formato.py` exige que sean iguales.
 */

/* Signos que el markdown permite escapar con `\`. */
const CITA_ESCAPABLES = "\\`*_{}[]()#+-.!|~<>$%&=:\"'/@^,;?";
/* La marca de destacado de AI Mode, en inglés (`[Highlight start]`) o en español
 * (`[Inicio del texto destacado]`), con o sin barras, y el espacio de alrededor. */
const CITA_DESTACADO = /[ \t]*\\*\[\s*(?:Highlight\s+(?:start|end)|(?:Inicio|Fin)\s+del\s+texto\s+destacado)\s*\\*\][ \t]*/gi;
/* Un índice de cita suelto de AI Mode: `[0]`, `\[12\]`. No `[208](url)`, que es un enlace. */
const CITA_INDICE = /[ \t]*\\*\[\d{1,3}\\*\](?!\()/g;
/* `[texto](url)`; el texto no cruza líneas ni corchetes. */
const CITA_ENLACE = /\[([^\[\]\n]+)\]\((?:[^()\s]|\([^()\s]*\))+\)/g;
/* Encabezado o viñeta al inicio de una línea. */
const CITA_INICIO_DE_LINEA = /^[ \t]*(?:#{1,6}[ \t]+|[-*+•][ \t]+|\d{1,2}[.)][ \t]+)/gm;
const CITA_LETRA = /[\p{L}\p{N}]/u;
const CITA_ESPACIO = /\s/u;

/** El texto sin las marcas de destacado, sin enlaces y sin encabezados ni viñetas. */
function citaSinRuido(texto) {
  const s = String(texto == null ? "" : texto).replace(CITA_DESTACADO, (m, ini, todo) => {
    const antes = todo.slice(0, ini), despues = todo.slice(ini + m.length);
    if (!antes.trim() || !despues.trim()) return "";
    /* Antes de una puntuación no queda espacio: «chilena [Highlight end] ,» → «chilena,». */
    return /^[\s\\]*[,.;:!?)\]…]/.test(despues) ? "" : " ";
  });
  return s.replace(CITA_INDICE, "").replace(CITA_ENLACE, "$1").replace(CITA_INICIO_DE_LINEA, "");
}

/** Los tramos de una cita: `[{ t: texto, b: negrita, i: cursiva }]`, ya sin
 *  markdown. Texto plano: quien lo pinte lo pone con `textContent`. */
function tramosDeCita(texto) {
  const s = citaSinRuido(texto);
  /* 1. Fichas: caracteres (los escapados ya resueltos, como literales) y
   *    corridas de `*` o `_` que pueden ser marcadores. */
  const fichas = [];
  for (let k = 0; k < s.length;) {
    const c = s[k];
    if (c === "\\") {
      let j = k;
      while (s[j] === "\\") j++;
      if (j < s.length && CITA_ESCAPABLES.includes(s[j]) && s[j] !== "\\") {
        fichas.push({ c: s[j] });
        k = j + 1;
      } else if (j >= s.length || s[j] === "\\") {
        fichas.push({ c: "\\" });
        k = j;
      } else {
        fichas.push({ c: "\\" });
        k++;
      }
      continue;
    }
    if (c === "*" || c === "_") {
      let j = k;
      while (s[j] === c) j++;
      fichas.push({ marca: c, n: j - k, largo: j - k });
      k = j;
      continue;
    }
    fichas.push({ c });
    k++;
  }
  /* 2. Quién puede abrir y quién cerrar, mirando el carácter de cada lado. */
  const car = (f) => (f ? (f.marca || f.c) : " ");
  fichas.forEach((f, x) => {
    if (!f.marca) return;
    const antes = car(fichas[x - 1]), despues = car(fichas[x + 1]);
    const abre = !CITA_ESPACIO.test(despues), cierra = !CITA_ESPACIO.test(antes);
    if (f.marca === "*") { f.abre = abre; f.cierra = cierra; }
    else { f.abre = abre && !CITA_LETRA.test(antes); f.cierra = cierra && !CITA_LETRA.test(despues); }
  });
  /* 3. Parejas: cada marcador que cierra busca hacia atrás el último que abre,
   *    del mismo signo. Dos y dos son negrita; si no, cursiva. */
  const abiertos = [];
  fichas.forEach((f) => {
    if (!f.marca) return;
    f.db = 0; f.di = 0;
    while (f.cierra && f.n > 0) {
      let a = abiertos.length - 1;
      while (a >= 0 && (abiertos[a].marca !== f.marca || abiertos[a].n === 0)) a--;
      if (a < 0) break;
      const o = abiertos[a];
      const usa = o.n >= 2 && f.n >= 2 ? 2 : 1;
      if (usa === 2) { o.db++; f.db--; } else { o.di++; f.di--; }
      o.n -= usa; f.n -= usa;
      abiertos.length = o.n > 0 ? a + 1 : a; // los de en medio quedan sin pareja
    }
    if (f.abre && f.n > 0) abiertos.push(f);
  });
  /* 4. Los tramos. Lo que sobra de un `*` sin pareja se quita, salvo un
   *    signo suelto que no podía ser marcador («5 * 3»): ese es texto. Lo que
   *    sobra de un `_` sin pareja es texto. */
  const tramos = [];
  let b = 0, i = 0;
  const poner = (t) => {
    const u = tramos[tramos.length - 1], nb = b > 0, ni = i > 0;
    if (u && u.b === nb && u.i === ni) u.t += t;
    else tramos.push({ t, b: nb, i: ni });
  };
  fichas.forEach((f) => {
    if (!f.marca) { poner(f.c); return; }
    if (f.n > 0 && (f.marca === "_" || (f.largo === 1 && !f.abre && !f.cierra))) poner(f.marca.repeat(f.n));
    b += f.db; i += f.di;
  });
  /* 5. Sin espacios en los bordes ni tramos vacíos. */
  if (tramos.length) {
    tramos[0].t = tramos[0].t.replace(/^\s+/, "");
    const u = tramos[tramos.length - 1];
    u.t = u.t.replace(/\s+$/, "");
  }
  const llenos = tramos.filter((x) => x.t);
  /* 6. Toda la cita en negrita (o en cursiva): no es el énfasis de un tramo. */
  const conLetras = llenos.filter((x) => CITA_LETRA.test(x.t));
  for (const k of ["b", "i"]) {
    if (conLetras.length && conLetras.every((x) => x[k])) llenos.forEach((x) => { x[k] = false; });
  }
  /* Juntar los vecinos que quedaron con el mismo formato. */
  return llenos.reduce((out, x) => {
    const u = out[out.length - 1];
    if (u && u.b === x.b && u.i === x.i) u.t += x.t;
    else out.push({ t: x.t, b: x.b, i: x.i });
    return out;
  }, []);
}

/** El texto plano de una cita, sin formato (para etiquetas y comparaciones). */
function textoDeCita(texto) {
  return tramosDeCita(texto).map((x) => x.t).join("");
}

/** Los nodos de una cita, listos para `append`: el texto sin formato va como
 *  cadena y la negrita y la cursiva como `strong`/`em` con `textContent`. */
function nodosDeCita(texto) {
  return tramosDeCita(texto).map((x) => {
    if (!x.b && !x.i) return x.t;
    const n = document.createElement(x.b ? "strong" : "em");
    if (x.b && x.i) {
      const em = document.createElement("em");
      em.textContent = x.t;
      n.append(em);
    } else n.textContent = x.t;
    return n;
  });
}
