/* Ejecuta el script del tema de `index.html` TAL CUAL se sirve, contra un DOM
 * y un almacenamiento de juguete, en una serie de situaciones. Imprime JSON;
 * quien asevera es pytest.
 *
 *   node tema_script_arnes.mjs <ruta-de-index.html>
 */
import { readFileSync } from "node:fs";
import vm from "node:vm";

const html = readFileSync(process.argv[2], "utf8");
const m = html.match(/<script>\s*([\s\S]*?)<\/script>/);
if (!m) throw new Error("index.html no trae el script del tema");
const codigo = m[1];
/* El script de tema del <head> de la portada (opcional): para ver que las dos páginas se entienden. */
const htmlPortada = process.argv[3] ? readFileSync(process.argv[3], "utf8") : null;
const mp = htmlPortada && htmlPortada.match(/<script>\s*([\s\S]*?)<\/script>/);
const codigoPortada = mp ? mp[1] : null;

/* Un mundo nuevo por situación. `opts`: guardado (valor inicial o "LANZA"),
 * oscuro (el sistema está en oscuro), sinMatchMedia, lanzaAlEscribir. */
function mundo(opts = {}) {
  const attrs = {};
  const almacen = opts.almacen || new Map();
  if (opts.guardado !== undefined && opts.guardado !== "LANZA") almacen.set("panel-tema", opts.guardado);
  const escrituras = [];
  const eventos = [];
  const oyentesConsulta = [];
  const consulta = {
    matches: !!opts.oscuro,
    addEventListener: (t, f) => { if (t === "change") oyentesConsulta.push(f); },
  };
  const oyentesVentana = {};
  const ventana = {
    matchMedia: opts.sinMatchMedia ? undefined : () => consulta,
    localStorage: {
      getItem: (k) => { if (opts.guardado === "LANZA") throw new Error("bloqueado"); return almacen.has(k) ? almacen.get(k) : null; },
      setItem: (k, v) => { if (opts.guardado === "LANZA" || opts.lanzaAlEscribir) throw new Error("bloqueado"); almacen.set(k, v); escrituras.push(["set", k, v]); },
      removeItem: (k) => { if (opts.guardado === "LANZA" || opts.lanzaAlEscribir) throw new Error("bloqueado"); almacen.delete(k); escrituras.push(["rm", k]); },
    },
    addEventListener: (t, f) => { (oyentesVentana[t] ||= []).push(f); },
  };
  const documento = {
    documentElement: { setAttribute: (k, v) => { attrs[k] = v; }, getAttribute: (k) => attrs[k] ?? null },
    dispatchEvent: (e) => { eventos.push(e.type); return true; },
  };
  const ctx = { window: ventana, document: documento, CustomEvent: class { constructor(t) { this.type = t; } } };
  ctx.window.window = ctx.window;
  vm.createContext(ctx);
  vm.runInContext(opts.codigo || codigo, ctx);
  return {
    attrs, almacen, escrituras, eventos, ventana,
    tema: () => attrs["data-tema"], elegido: () => (ventana.temaPanel ? ventana.temaPanel.estado() : undefined),
    sistemaCambia: (oscuro) => { consulta.matches = oscuro; oyentesConsulta.forEach((f) => f({ matches: oscuro })); },
    otraPestana: (clave, valor) => {
      if (valor === null) almacen.delete(clave); else almacen.set(clave, valor);
      (oyentesVentana.storage || []).forEach((f) => f({ key: clave }));
    },
  };
}

const s = {};
{ const w = mundo({ oscuro: false }); s.nada_claro = [w.tema(), w.elegido()]; }
{ const w = mundo({ oscuro: true }); s.nada_oscuro = [w.tema(), w.elegido()]; }
{ const w = mundo({ guardado: "oscuro", oscuro: false }); s.guardado_oscuro_sistema_claro = [w.tema(), w.elegido()]; }
{ const w = mundo({ guardado: "claro", oscuro: true }); s.guardado_claro_sistema_oscuro = [w.tema(), w.elegido()]; }
{ const w = mundo({ guardado: "azul", oscuro: true }); s.guardado_basura = [w.tema(), w.elegido()]; }
{ const w = mundo({ guardado: "LANZA", oscuro: true });
  s.sin_almacenamiento = [w.tema(), w.elegido()];
  w.ventana.temaPanel.elegir("claro");
  s.sin_almacenamiento_elige = [w.tema(), w.elegido(), w.ventana.temaPanel.estado()]; }
{ const w = mundo({ lanzaAlEscribir: true, oscuro: false }); w.ventana.temaPanel.elegir("oscuro"); s.escritura_falla_aplica = [w.tema(), w.elegido()]; }
{ const w = mundo({ oscuro: false });
  w.sistemaCambia(true); const a = w.tema();
  w.sistemaCambia(false); const b = w.tema();
  s.en_vivo_en_sistema = [a, b]; }
{ const w = mundo({ guardado: "claro", oscuro: false });
  w.sistemaCambia(true); s.en_vivo_forzado_no_cambia = [w.tema()];
  w.ventana.temaPanel.elegir("sistema"); s.en_vivo_sistema_no_es_eleccion = [w.tema(), w.elegido()]; }
{ const w = mundo({ oscuro: false });
  w.ventana.temaPanel.elegir("oscuro"); const a = [w.almacen.get("panel-tema") ?? null, w.tema()];
  w.ventana.temaPanel.elegir("claro"); const b = [w.almacen.get("panel-tema") ?? null, w.tema()];
  s.persistencia = [a, b]; }
{ const w = mundo({ oscuro: false }); w.ventana.temaPanel.elegir("verde"); w.ventana.temaPanel.elegir(undefined);
  s.invalido_ignorado = [w.tema(), w.elegido(), w.escrituras.length]; }
{ const w = mundo({ sinMatchMedia: true }); s.sin_matchmedia = [w.tema(), w.elegido()]; }
{ const w = mundo({ oscuro: false }); const antes = w.eventos.length; w.ventana.temaPanel.elegir("oscuro");
  s.evento = [antes, w.eventos.length, w.eventos[w.eventos.length - 1]]; }
{ const w = mundo({ oscuro: false }); w.otraPestana("panel-tema", "oscuro"); s.otra_pestana = [w.tema(), w.elegido()];
  w.otraPestana("panel-tema", null); s.otra_pestana_borra = [w.tema(), w.elegido()];
  w.otraPestana("otra-clave", "oscuro"); s.otra_clave_ignorada = [w.tema()]; }
{ const w = mundo({ lanzaAlEscribir: true, oscuro: false }); w.ventana.temaPanel.elegir("oscuro");
  w.otraPestana("otra-clave", "x"); s.otra_clave_no_pisa_lo_no_guardado = [w.tema(), w.elegido()]; }
{ const w = mundo({ oscuro: false }); s.estados = w.ventana.temaPanel.estados; }
/* El valor del tercer modo de antes («sistema») guardado: se trata como sin elección y sigue al dispositivo. */
{ const w = mundo({ guardado: "sistema", oscuro: true }); const a = [w.tema(), w.elegido()];
  w.sistemaCambia(false); s.heredado_sistema = [a, [w.tema(), w.elegido()]]; }
/* Las dos páginas: lo elegido en el panel lo respeta la portada y al revés (misma clave, mismos valores). */
if (codigoPortada) {
  const enPortada = (almacen, oscuro) => { const w = mundo({ almacen, oscuro, codigo: codigoPortada }); return w.attrs["data-mf-tema"]; };
  const panel = mundo({ oscuro: false }); panel.ventana.temaPanel.elegir("oscuro");
  const a = enPortada(panel.almacen, false);
  panel.ventana.temaPanel.elegir("claro");
  const b = enPortada(panel.almacen, true);
  const desdePortada = new Map([["panel-tema", "oscuro"]]);
  const c = mundo({ almacen: desdePortada, oscuro: false }).tema();
  const sinNada = enPortada(new Map(), true);
  s.portada = { panelOscuro: a, panelClaro: b, portadaOscuro: c, sinEleccion: sinNada };
}

process.stdout.write(JSON.stringify(s));
