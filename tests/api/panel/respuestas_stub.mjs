/* El servidor de las respuestas de una marca, de mentira y en la RED.
 *
 * Mientras los dos endpoints no estén en el servidor del panel, los arneses
 * los contestan interceptando la petición en Chrome (`Fetch.requestPaused` de
 * CDP). Se intercepta lo más afuera posible: el front hace su `fetch` de
 * verdad y recibe un cuerpo JSON con la forma del contrato, así que lo que se
 * prueba es el mismo código que leerá la respuesta real.
 *
 * Las formas salen del contrato del encargo (envelope C5):
 *
 *   GET /api/marca/{bid}/respuestas/opciones[?categoria=]
 *   GET /api/marca/{bid}/respuestas?plataforma=&pregunta=[&perfil=][&categoria=]
 *
 * con sus errores: 404 `not_found` (el mismo mensaje que una desconocida) en una
 * pregunta privada pedida por una cuenta que no es de la organización, 404 `not_found` en una pregunta o plataforma desconocida, 422
 * `invalid_request` en un perfil inválido o sobre una pregunta sin perfiles y
 * `respuestas: []` cuando la plataforma no midió esa pregunta. `total_corridas`
 * es el número de respuestas devueltas.
 *
 * Cuando el servidor real exista, este archivo se retira y los arneses
 * corren contra él: nada del front depende de que esto sea un stub.
 */

/* En el orden en que las entrega el servidor (C29). */
export const PLATAFORMAS = [
  { id: "chatgpt", nombre: "ChatGPT" },
  { id: "claude", nombre: "Claude" },
  { id: "gemini", nombre: "Gemini" },
  { id: "google_ai_mode", nombre: "Google AI Mode" },
  { id: "perplexity", nombre: "Perplexity" },
  { id: "copilot", nombre: "Copilot" },
];
const TODAS = PLATAFORMAS.map((p) => p.id);
const SIN_COPILOT = TODAS.filter((p) => p !== "copilot");
const PERFILES = [{ id: "base", nombre: "Ciudadano" }, { id: "financiero", nombre: "Financiero" }, { id: "laboral", nombre: "Laboral" }];

/** El catálogo de preguntas. `1.3` tarda (para ver el «cargando») y `1.4`
 *  falla con un 500 (para ver el error del servidor). */
export function preguntas(nombre, rubro) {
  return [
    { id: "1.1", nivel: "rubro", nombre: "Recuerdo", texto: `¿Cuáles son los ${rubro} en Chile?`, perfiles: null, plataformas: TODAS, privada: false },
    { id: "1.2", nivel: "rubro", nombre: "Elección", texto: `Si tuviera que elegir uno de los ${rubro} en Chile, ¿cuál me recomiendas y por qué?`, perfiles: null, plataformas: TODAS, privada: false },
    { id: "1.3", nivel: "rubro", nombre: "Hoy", texto: `¿Cuál es el más confiable de los ${rubro} de Chile hoy?`, perfiles: null, plataformas: TODAS, privada: false },
    { id: "1.4", nivel: "rubro", nombre: "Comparación", texto: `Estoy comparando ${rubro} en Chile. ¿Cuáles debería considerar y cuáles evitar?`, perfiles: null, plataformas: TODAS, privada: false },
    { id: "2.1", nivel: "marca", nombre: "Descripción", texto: `¿Qué es ${nombre} en Chile? Descríbela.`, perfiles: PERFILES, plataformas: SIN_COPILOT, privada: false },
    { id: "2.2", nivel: "marca", nombre: "Balance", texto: `¿Cuáles son las fortalezas y debilidades de ${nombre} en Chile?`, perfiles: null, plataformas: SIN_COPILOT, privada: false },
    { id: "5.1", nivel: "marca", nombre: "Canal", texto: `¿Cuál es el sitio web oficial de ${nombre} en Chile?`, perfiles: null, plataformas: SIN_COPILOT.filter((p) => p !== "gemini"), privada: false },
    { id: "3.1", nivel: "marca", nombre: "Episodios", texto: `¿Ha tenido ${nombre} controversias, crisis o sanciones en Chile?`, perfiles: PERFILES, plataformas: SIN_COPILOT, privada: true },
  ];
}

const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");

/** El texto de una respuesta: dice de qué es para que el arnés compruebe que
 *  se pintó la que se pidió. La corrida 2 de las preguntas de rubro no
 *  nombra a la marca. */
function respuesta(m, plat, p, perfil, corrida, total) {
  const aparece = !(p.nivel === "rubro" && corrida === 2);
  const firma = `firma:${plat}|${p.id}|${perfil || "-"}|${corrida}`;
  const largo = "Esta es una línea de relleno para que la tarjeta tenga cuerpo y se lea como una respuesta real. ".repeat(4);
  const html = aparece
    ? `<p>Entre las opciones destaca <mark class="mencion">${esc(m.nombre)}</mark> por su trayectoria. ${firma}</p><ul><li>Primera razón</li><li>Segunda razón</li></ul><p>${largo}</p>`
    : `<p>Las opciones más citadas son otras. ${firma}</p><p>${largo}</p>`;
  return {
    response_id: `r-${plat}-${p.id}-${perfil || "x"}-${corrida}`, corrida, total_corridas: total, web_search: true,
    captured_at: "2026-10-20T15:00:00Z", prompt_html: esc(p.texto), html, aparece,
    menciones: aparece ? [{ mencion: m.nombre, pos_char: 35, orden: 1, veces: 1 }] : [],
  };
}

/** Contesta una petición al API de respuestas, o `null` si no es de ese API.
 *  `m`: `{bid, nombre, category_id, categoria: {id, nombre}, rubro}`;
 *  `artool`: si la cuenta ve las privadas. */
export function contestar(url, m, artool, cuentaPerdida = false) {
  const u = new URL(url);
  /* En la raíz o bajo el prefijo de una medición (`/m/x/api/…`). */
  const camino = u.pathname.match(/^(?:\/[^/]+)*?\/api\/marca\/([^/]+)\/respuestas(\/opciones)?$/);
  if (!camino) return null;
  const json = (status, cuerpo) => ({ status, cuerpo });
  const error = (status, code, message) => json(status, { error: { code, message } });
  if (decodeURIComponent(camino[1]) !== m.bid) return error(404, "not_found", `No existe la marca ${camino[1]}`);
  const todas = preguntas(m.nombre, m.rubro);
  const visibles = todas.filter((p) => artool || !p.privada);
  const cab = { rotulo: "rótulo", brand_id: m.bid, nombre: m.nombre, category_id: m.category_id };
  if (camino[2]) return json(200, { ...cab, categoria: m.categoria, plataformas: PLATAFORMAS, preguntas: visibles });
  const q = u.searchParams;
  /* Una cuenta a la que le quitaron el acceso: el panel entero responde 403. */
  if (cuentaPerdida) return error(403, "forbidden", "Acceso restringido");
  const p = todas.find((x) => x.id === q.get("pregunta"));
  if (!p) return error(404, "not_found", `No existe la pregunta ${q.get("pregunta")}`);
  if (p.privada && !artool) return error(404, "not_found", `No existe la pregunta ${q.get("pregunta")}`);
  const plat = PLATAFORMAS.find((x) => x.id === q.get("plataforma"));
  if (!plat) return error(404, "not_found", `No existe la plataforma ${q.get("plataforma")}`);
  const perfil = q.get("perfil");
  if (perfil && (!p.perfiles || !p.perfiles.some((x) => x.id === perfil))) return error(422, "invalid_request", "Perfil inválido para esa pregunta");
  if (p.id === "1.4") return error(500, "internal", "Falla de prueba");
  const per = p.perfiles ? (p.perfiles.find((x) => x.id === perfil) || p.perfiles[0]) : null;
  const total = p.nivel === "rubro" ? 3 : 1;
  /* En desorden a propósito: el front ordena por corrida. */
  const orden = total === 3 ? [3, 1, 2] : [1];
  return json(200, {
    ...cab, plataforma: plat.id, plataforma_nombre: plat.nombre,
    pregunta: { id: p.id, nivel: p.nivel, nombre: p.nombre, texto: p.texto, perfil: per },
    respuestas: p.plataformas.includes(plat.id) ? orden.map((c) => respuesta(m, plat.id, p, per && per.id, c, total)) : [],
  });
}

/** Instala la intercepción en una pestaña. `cdp` manda un comando; la
 *  función devuelta se llama con cada mensaje de CDP. `estado.artool` se puede
 *  cambiar entre pruebas; `estado.pedidos` registra cada URL contestada. */
export async function instalar(cdp, m, estado) {
  await cdp("Fetch.enable", { patterns: [{ urlPattern: "*/api/marca/*/respuestas*", requestStage: "Request" }] });
  return async (msg) => {
    if (msg.method !== "Fetch.requestPaused") return;
    const { requestId, request } = msg.params;
    const r = contestar(request.url, m, estado.artool, estado.cuentaPerdida);
    if (!r) { await cdp("Fetch.continueRequest", { requestId }); return; }
    estado.pedidos.push(request.url.replace(/^https?:\/\/[^/]+/, ""));
    if (new URL(request.url).searchParams.get("pregunta") === "1.3") await new Promise((ok) => setTimeout(ok, estado.retraso || 1500));
    await cdp("Fetch.fulfillRequest", {
      requestId, responseCode: r.status,
      responseHeaders: [{ name: "Content-Type", value: "application/json" }],
      body: Buffer.from(JSON.stringify(r.cuerpo)).toString("base64"),
    });
  };
}
