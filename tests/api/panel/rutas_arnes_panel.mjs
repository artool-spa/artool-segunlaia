/* ¿Tiene dirección cada vista del panel, y lleva la dirección a la vista?
 *
 * Son DOS preguntas y la segunda es la que vale. Publicar la URL y no
 * leerla da un panel que escribe direcciones bonitas en la barra y las
 * ignora al pegarlas: el enlace que mandas no llega a ninguna parte y en la
 * pantalla de quien lo publicó se ve perfecto. Por eso acá cada dirección
 * se prueba de ida —navegando con clicks y LEYENDO la barra— y de vuelta
 * —pegándola en un documento LIMPIO y mirando dónde cae.
 *
 * «Documento limpio» es literal: antes de cada pegada se va a `about:blank`
 * y recién después a la URL, para que el documento se cargue de cero. Un
 * `Page.navigate` de `#/a` a `#/b` sobre el mismo documento NO recarga
 * nada: probaría el `hashchange`, que es otra cosa, y dejaría sin probar
 * justamente el arranque desde una URL profunda.
 *
 * Atrás y Adelante se manejan con el historial DEL NAVEGADOR
 * (`Page.getNavigationHistory` + `Page.navigateToHistoryEntry`), que es lo
 * que hacen los botones, y no disparando un evento a mano: un `hashchange`
 * sintético pasa aunque el historial no tenga ninguna entrada.
 *
 * Chrome headless por CDP, sin un solo paquete de npm. Imprime JSON por
 * stdout; quien asevera es pytest.
 */
import { mkdtempSync, readFileSync, rmSync, existsSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { esperarPuerto } from "../../arranque_chrome.mjs";
import { lanzarChrome, perfilTemporal } from "../../navegador.mjs";
import { instalar } from "./respuestas_stub.mjs";

const base = process.argv[2];
const chrome = process.argv[3];

const perfil = perfilTemporal("rutas-panel");
const proc = lanzarChrome(chrome, [
  "--headless=new", "--disable-gpu", "--no-sandbox", "--hide-scrollbars",
  "--window-size=1280,900", "--remote-debugging-port=0",
  `--user-data-dir=${perfil}`,
  "--no-first-run", "--no-default-browser-check", "--disable-extensions",
  "--disable-background-networking", "--disable-sync", "--disable-crash-reporter",
  // Nada de red: el único host alcanzable es el servidor del test. El SDK
  // de Firebase va en el <head> y no tiene por qué llegar.
  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",
  "about:blank",
], { stdio: ["ignore", "ignore", "pipe"] }); // stderr: lo lee esperarPuerto

const dormir = (ms) => new Promise((r) => setTimeout(r, ms));

const puerto = () => esperarPuerto(perfil, proc);

/* Lo que se mira de la pantalla, en una sola lectura.
 *
 * Van juntos la BARRA y lo PINTADO porque la falla que importa es que se
 * separen: una vista con la URL de otra se ve bien en cualquiera de las dos
 * mitades mirada sola. */
const ESTADO = `(() => {
  const q = (s) => document.querySelector(s);
  const migasN = document.getElementById("migas");
  const vistaN = document.getElementById("vista");
  const vacia = {
    href: location.href, hash: location.hash, encabezado: "", vacio: "",
    notas: [], migas: [], filas: 0, tarjetas: 0, volteada: null,
    respuestas: 0, superficies: 0, indice: 0, texto: "",
  };
  /* El panel puede NO estar: con el defecto puesto, Atrás se sale a
   * \`about:blank\`. Eso se devuelve como un estado —\`fuera\`— y no se deja
   * reventar la lectura: un arnés que explota le quita el veredicto a los
   * otros veinte tests, y «no pude mirar» no es «no pasó nada». */
  if (!migasN || !vistaN) return { ...vacia, fuera: true };
  /* El encabezado de lo que se está MIRANDO. En la grilla hay 55 dorsos
   * en el DOM, cada uno con su \`h2\`, y todos menos el de la tarjeta dada
   * vuelta están de espaldas: un \`querySelector("#vista h2")\` a secas
   * devolvería el de la primera tarjeta alfabética, que no es lo que nadie
   * ve. Si hay una tarjeta dada vuelta, su encabezado es EL encabezado; si
   * no, el único \`h2\` posible es el de una vista que no es la grilla. */
  /* La lista de rubros es lo que antes era la grilla; el desglose de un
   * rubro, lo que antes era su tarjeta dada vuelta. */
  const volteadaN = vistaN.querySelector(".cg-desglose");
  const encabezado = volteadaN
    ? (volteadaN.dataset.nombre || "")
    : vistaN.querySelector(".cg-portada") ? ""
    : (vistaN.querySelector(":scope > :not(.grilla) h2")?.textContent || "");
  return {
    fuera: false,
    href: location.href,
    hash: location.hash,
    encabezado,
    vacio: q("#vista .vacio")?.textContent || "",
    notas: [...document.querySelectorAll("#vista p.nota")].map((n) => n.textContent),
    migas: [...migasN.children]
      .filter((n) => !n.classList.contains("sep"))
      .map((n) => ({ texto: n.textContent.trim(), esBoton: n.tagName === "BUTTON" })),
    /* Las filas de marca que se están viendo. En la grilla con una tarjeta
     * dada vuelta son las de ESA tarjeta: los otros 54 dorsos están en el
     * DOM y de espaldas, y contarlos diría que la pantalla muestra 427
     * marcas cuando muestra las de una categoría. */
    filas: volteadaN ? volteadaN.querySelectorAll(".cg-rk:first-of-type .cg-rk-fila").length
      : vistaN.querySelectorAll(":scope > :not(.grilla) .fila").length,
    tarjetas: document.querySelectorAll("#vista .cg-lista .cg-fila").length,
    volteada: volteadaN ? volteadaN.dataset.categoria : null,
    respuestas: document.querySelectorAll("#vista .respuesta").length,
    /* Las tarjetas de la página de respuestas de una marca. */
    tarjetasDeRespuesta: document.querySelectorAll("#vista .rsp-tarjeta").length,
    pregunta: (document.getElementById("rsp-pregunta") || {}).value || null,
    superficies: document.querySelectorAll("#vista .superficie").length,
    /* Las tarjetas del índice: lo que reconoce a la ficha de una marca. */
    indice: document.querySelectorAll("#vista .ficha .indice .card").length,
    texto: vistaN.textContent.slice(0, 600),
  };
})()`;

/* Los clicks del camino profundo, por su NOMBRE y no por su posición: el
 * fixture solo tiene superficies y respuestas para `mutual` en `gemini`, y
 * un `querySelector` a secas agarraría ACHS y ChatGPT. La superficie se
 * busca por el NOMBRE que el panel muestra —«Gemini»— y no por su
 * identificador: la pantalla dejó de dibujar identificadores. */
const CLIC_EN_LA_TARJETA = `document.querySelector('#vista .cg-fila[data-categoria="mutuales-seguridad"] .cg-ver').click()`;
/* La fila se busca DENTRO de la tarjeta dada vuelta: los otros 54 dorsos
 * están en el DOM y de espaldas, y uno de ellos puede llamarse igual. */
const CLIC_EN_MUTUAL = `[...document.querySelectorAll("#vista .cg-desglose .cg-rk-fila")]
  .find((f) => f.textContent.includes("Mutual de Seguridad")).closest("li").querySelector(".cg-rk-ir").click()`;
/* La ficha ya no enlaza al detalle por plataforma: a la vista de una
 * plataforma se llega con la función de navegación (la que usaba ese
 * enlace), que es la que tiene que publicar la dirección. */
const CLIC_EN_GEMINI = `verCelda("mutual", "gemini")`;
/* La entrada a las respuestas llega con la zona cualitativa, después de la ficha. */
const CLIC_EN_RESPUESTAS = `document.querySelector("#vista .ficha .rsp-entrada button").click()`;

async function main() {
  const p = await puerto();
  const info = await (await fetch(`http://127.0.0.1:${p}/json/list`)).json();
  const blanco = info.find((t) => t.type === "page");
  const ws = new WebSocket(blanco.webSocketDebuggerUrl);
  await new Promise((ok, mal) => { ws.onopen = ok; ws.onerror = mal; });

  let n = 0;
  const pend = new Map();
  let alEvento = () => {};
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data);
    if (msg.id && pend.has(msg.id)) { pend.get(msg.id)(msg); pend.delete(msg.id); }
    else alEvento(msg);
  };
  const cdp = (method, params = {}) => new Promise((ok) => {
    const id = ++n; pend.set(id, ok);
    ws.send(JSON.stringify({ id, method, params }));
  });
  const evaluar = async (expr) => {
    const r = await cdp("Runtime.evaluate", {
      expression: expr, returnByValue: true, awaitPromise: true,
    });
    if (r.result?.exceptionDetails) {
      throw new Error(JSON.stringify(r.result.exceptionDetails));
    }
    return r.result.result.value;
  };

  await cdp("Page.enable");
  await cdp("Runtime.enable");
  /* Los endpoints de las respuestas, contestados en la red (ver el stub). */
  alEvento = await instalar(cdp, { bid: "mutual", nombre: "Mutual de Seguridad", category_id: "mutuales-seguridad",
    categoria: { id: "mutuales-seguridad", nombre: "Mutuales de seguridad" }, rubro: "mutuales de seguridad" },
  { artool: true, pedidos: [] });

  /** Espera a que el panel haya terminado de pintar ALGO.
   *
   *  No alcanza con que se vaya el «Cargando…»: una pantalla que no se
   *  pintó nunca tampoco lo tiene. Se exige además que `#vista` tenga
   *  contenido, que es lo que distingue «terminó» de «quedó en blanco». */
  async function listo() {
    for (let i = 0; i < 200; i++) {
      const ok = await evaluar(`(() => {
        const v = document.getElementById("vista");
        /* Sin panel no hay nada pintado, y eso NO es «listo»: durante
         * el paso por about:blank el documento todavía no es el del
         * panel, y darlo por bueno devolvería la pantalla equivocada. */
        if (!v) return false;
        return !v.querySelector(".cargando, .rsp-cargando") && v.textContent.trim().length > 0;
      })()`).catch(() => false);
      if (ok) return true;
      await dormir(50);
    }
    return false;
  }

  /** Un documento NUEVO en esta URL. El paso por `about:blank` no es
   *  decorativo: sin él un cambio de solo-fragmento no recarga nada. */
  async function pegar(url) {
    await cdp("Page.navigate", { url: "about:blank" });
    await dormir(60);
    await cdp("Page.navigate", { url });
    const ok = await listo();
    return { ...(await evaluar(ESTADO)), pinto: ok, pedida: url };
  }

  const salida = { base };

  /* ── 1 · De IDA: navegar con clicks y leer la barra ─────────────────── */
  salida.ida = {};
  await pegar(base);
  salida.ida.grilla = await evaluar(ESTADO);

  // Dar vuelta una tarjeta ES navegar: la categoría pasa a ser la pantalla.
  await evaluar(CLIC_EN_LA_TARJETA);
  await listo();
  salida.ida.categoria = await evaluar(ESTADO);

  await evaluar(CLIC_EN_MUTUAL);
  await listo();
  salida.ida.marca = await evaluar(ESTADO);

  for (let i = 0; i < 200 && !(await evaluar(`!!document.querySelector("#vista .ficha .rsp-entrada")`)); i++) await dormir(50);
  await evaluar(CLIC_EN_RESPUESTAS);
  await dormir(50);
  await listo();
  salida.ida.respuestas = await evaluar(ESTADO);

  await evaluar(CLIC_EN_GEMINI);
  await listo();
  salida.ida.celda = await evaluar(ESTADO);

  /* ── 2 · De VUELTA: la misma dirección, pegada en un documento limpio ── */
  salida.pegadas = {};
  for (const [clave, sufijo] of [
    ["raiz", ""],
    ["grilla", "#/categorias"],
    ["categoria", "#/categoria/mutuales-seguridad"],
    ["marca", "#/marca/mutual"],
    ["celda", "#/marca/mutual/superficie/gemini"],
    ["respuestas", "#/marca/mutual/respuestas?plataforma=gemini&pregunta=2.2"],
    // Las direcciones VIEJAS. El panel no las escribe nunca más, pero están
    // pegadas en conversaciones: tienen que llegar a algo correcto, no a
    // «enlace no encontrado».
    ["viejoRanking", "#/ranking"],
    ["viejoRankingCategoria", "#/ranking?categoria=mutuales-seguridad"],
    ["viejoRankingOrden", "#/ranking?categoria=mutuales-seguridad&orden=percentil"],
    ["viejoOrdenSolo", "#/ranking?orden=percentil"],
  ]) {
    salida.pegadas[clave] = await pegar(base + sufijo);
  }

  /* ── 3 · Recargar no pierde el lugar ────────────────────────────────── */
  await pegar(base + "#/marca/mutual/superficie/gemini");
  await cdp("Page.reload");
  await listo();
  salida.recarga = await evaluar(ESTADO);

  /* ── 4 · Direcciones que no llevan a ninguna parte ───────────────────── */
  salida.invalidas = {};
  for (const [clave, sufijo] of [
    ["sinGramatica", "#/zapato"],
    ["marcaSinId", "#/marca"],
    ["marcaInexistente", "#/marca/no-existe"],
    ["categoriaInexistente", "#/categoria/no-existe"],
    ["superficieInexistente", "#/marca/mutual/superficie/zapato"],
    ["respuestasDeMarcaInexistente", "#/marca/no-existe/respuestas"],
    ["respuestasDePreguntaInexistente", "#/marca/mutual/respuestas?pregunta=9.9"],
    ["viejoRankingCategoriaInexistente", "#/ranking?categoria=no-existe"],
    ["porcentajeSuelto", "#/marca/%"],
  ]) {
    salida.invalidas[clave] = await pegar(base + sufijo);
  }

  /* ── 5 · Atrás y Adelante, con el historial del navegador ───────────── */
  const historia = async () => {
    const h = (await cdp("Page.getNavigationHistory")).result;
    return h;
  };
  const mover = async (paso) => {
    const h = await historia();
    const destino = h.entries[h.currentIndex + paso];
    if (!destino) return false;
    await cdp("Page.navigateToHistoryEntry", { entryId: destino.id });
    /* Primero que la BARRA sea la del destino, y recién después esperar la
     * pintura. Al revés, `listo()` puede dar por buena la vista ANTERIOR,
     * que sigue en pie y sin «Cargando…» hasta que el panel reacciona: el
     * test leería la pantalla de antes y pasaría con el historial roto. */
    for (let i = 0; i < 200; i++) {
      if (await evaluar(`location.href`) === destino.url) break;
      await dormir(25);
    }
    await listo();
    return true;
  };

  await pegar(base);
  await evaluar(CLIC_EN_LA_TARJETA);
  await listo();
  await evaluar(CLIC_EN_MUTUAL);
  await listo();

  salida.historial = { pasos: [] };
  salida.historial.pasos.push({ paso: "marca", ...(await evaluar(ESTADO)) });
  salida.historial.pudoAtras1 = await mover(-1);
  salida.historial.pasos.push({ paso: "atras1", ...(await evaluar(ESTADO)) });
  salida.historial.pudoAtras2 = await mover(-1);
  salida.historial.pasos.push({ paso: "atras2", ...(await evaluar(ESTADO)) });
  salida.historial.pudoAdelante = await mover(+1);
  salida.historial.pasos.push({ paso: "adelante", ...(await evaluar(ESTADO)) });

  /* Cuántas entradas de historial dejó cada salto. Un panel que publica la
   * URL dos veces por navegación «funciona» en pantalla y obliga a apretar
   * Atrás dos veces para moverse una: el defecto solo se ve contando. */
  const h = await historia();
  salida.historial.entradas = h.entries.map((e) => e.url);
  salida.historial.indice = h.currentIndex;

  process.stdout.write(JSON.stringify(salida, null, 1));
  ws.close();
}

/* La limpieza NO puede voltear el test: Chrome sigue escribiendo su perfil
 * unos milisegundos después del SIGKILL y un `rmSync` inmediato explota con
 * ENOTEMPTY — un falso rojo intermitente con el JSON ya impreso. */
async function limpiar() {
  proc.kill("SIGKILL");
  await new Promise((ok) => (proc.exitCode === null ? proc.once("exit", ok) : ok()));
  for (let i = 0; i < 20; i++) {
    try { rmSync(perfil, { recursive: true, force: true }); return; }
    catch { await dormir(100); }
  }
}

let falla = null;
try { await main(); } catch (e) { falla = e; }
await limpiar();
if (falla) { console.error(falla?.stack || String(falla)); process.exit(1); }
