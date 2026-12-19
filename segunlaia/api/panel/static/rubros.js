/* La página de rubros y el desglose de un rubro.
 *
 * Los datos son los de `GET /api/categorias/orden`:
 *   { categorias: [{ category_id, nombre, respuestas,
 *                    marcas: [{ brand_id, nombre, visibilidad, confiabilidad,
 *                               recomendacion, puesto }] }] }
 * Las cifras pueden faltar (`null`): una marca sin dato en una dimensión va al
 * final de ese ranking, sin puesto.
 *
 * Expone `window.Rubros` con tres piezas que usa `app.js`:
 *   pintar(v, datos, alElegir, admin)
 *                                   la lista de rubros en el nodo `v`. `admin`
 *                                   (solo panel interno, solo Administración):
 *                                   `{ alternar, solicitar, despublicar, ver,
 *                                   confirmar, descartar, viva, recargar }`
 *                                   (ver `accionesDePublicacion` en `app.js`);
 *                                   sin él, no hay botones.
 *   desglose(datos, cid, logoDe, alMarca, alVolver)
 *                                   el nodo del desglose de un rubro, o `null`
 *                                   si el rubro no viene en los datos.
 *   laurel()                        el laurel de los tres primeros puestos.
 *
 * La lista no lleva cifras: el puntaje no es comparable entre rubros. Las
 * cifras viven en el desglose, donde todas las marcas son del mismo rubro.
 */
(() => {
  /* Lo que la persona escribió en el buscador sobrevive a ir y volver. */
  /* `oyentes`: los de la página (Escape y clic fuera) de la grilla en
   * pantalla; se cortan al volver a pintarla. */
  const estado = { buscar: "", oyentes: null };

  const MENOS = "−";
  const fmt = (v) => Number(v).toLocaleString("es-CL", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const cifra = (v, signo) => {
    if (v === null || v === undefined || Number.isNaN(v)) return "—";
    if (!signo) return fmt(v);
    return (v > 0.05 ? "+" : v < -0.05 ? MENOS : "") + fmt(Math.abs(v));
  };
  const sinTildes = (s) => String(s || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
  const sinMovimiento = () => window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const porNombre = (a, b) => a.nombre.localeCompare(b.nombre, "es");

  /* Cortes de pantalla (los mismos de `rubros.css`): teléfono y, para los
   * rankings del rubro, hasta la tableta. */
  const TELEFONO = "(max-width: 620px)";
  const HASTA_TABLETA = "(max-width: 900px)";
  const cortePista = (esRanking) => (esRanking ? HASTA_TABLETA : TELEFONO);
  /* El texto del buscador de marcas del rubro: en el teléfono avisa también que se desliza. */
  const textoDelBuscador = (total, telefono) =>
    (telefono ? `${total} ${total === 1 ? "marca" : "marcas"}: busca aquí o desliza abajo.` : "Buscar marca");

  function el(tag, clase, texto) {
    const n = document.createElement(tag);
    if (clase) n.className = clase;
    if (texto !== undefined && texto !== null) n.textContent = String(texto);
    return n;
  }
  const NS = "http://www.w3.org/2000/svg";
  function svg(tag, at) {
    const n = document.createElementNS(NS, tag);
    for (const k in at) n.setAttribute(k, at[k]);
    return n;
  }

  /* Íconos de trazo, uno por rubro (24×24). Un rubro sin ícono propio lleva
   * el genérico. */
  const ICONOS = {
    "acuicultura": ["M7.5 10c2.2-3.6 8.3-4 12 0-3.7 4-9.8 3.6-12 0Z", "M7.5 10 4 7v6z", "M16 9.4h.01", "M3 18c1.5 0 1.5-1 3-1s1.5 1 3 1 1.5-1 3-1 1.5 1 3 1 1.5-1 3-1 1.5 1 3 1"],
    "aerolineas": ["M17.8 19.2 16 11l3.5-3.5C21 6 21.5 4 21 3c-1-.5-3 0-4.5 1.5L13 8 4.8 6.2c-.5-.1-.9.1-1.1.5l-.3.5c-.2.5-.1 1 .3 1.3L9 12l-2 3H4l-1 1 3 2 2 3 1-1v-3l3-2 3.5 5.3c.3.4.8.5 1.3.3l.5-.2c.4-.3.6-.7.5-1.2z"],
    "afp": ["M2 8a6 6 0 1 0 12 0a6 6 0 1 0-12 0", "M18.09 10.37A6 6 0 1 1 10.34 18", "M9.9 6H7.3a1 1 0 0 0 0 2h1.4a1 1 0 0 1 0 2H6.1", "M8 4.8v6.4", "M17.9 14.4H15.3a1 1 0 0 0 0 2h1.4a1 1 0 0 1 0 2H14.1", "M16 13.2v6.4"],
    "agencias-marketing": ["m3 11 18-5v12L3 14v-3z", "M11.6 16.8a3 3 0 1 1-5.8-1.6"],
    "alimentos": ["M2 22 16 8", "M3.47 12.53 5 11l1.53 1.53a3.5 3.5 0 0 1 0 4.94L5 19l-1.53-1.53a3.5 3.5 0 0 1 0-4.94Z", "M7.47 8.53 9 7l1.53 1.53a3.5 3.5 0 0 1 0 4.94L9 15l-1.53-1.53a3.5 3.5 0 0 1 0-4.94Z", "M11.47 4.53 13 3l1.53 1.53a3.5 3.5 0 0 1 0 4.94L13 11l-1.53-1.53a3.5 3.5 0 0 1 0-4.94Z", "M20 2h2v2a4 4 0 0 1-4 4h-2V6a4 4 0 0 1 4-4Z", "M11.47 17.47 13 19l-1.53 1.53a3.5 3.5 0 0 1-4.94 0L5 19l1.53-1.53a3.5 3.5 0 0 1 4.94 0Z", "M15.47 13.47 17 15l-1.53 1.53a3.5 3.5 0 0 1-4.94 0L9 15l1.53-1.53a3.5 3.5 0 0 1 4.94 0Z", "M19.47 9.47 21 11l-1.53 1.53a3.5 3.5 0 0 1-4.94 0L13 11l1.53-1.53a3.5 3.5 0 0 1 4.94 0Z"],
    "automotriz": ["M19 17h2c.6 0 1-.4 1-1v-3c0-.9-.7-1.7-1.5-1.9C18.7 10.6 16 10 16 10s-1.3-1.4-2.2-2.3c-.5-.4-1.1-.7-1.8-.7H5c-.6 0-1.1.4-1.4.9l-1.4 2.9A3.7 3.7 0 0 0 2 12v4c0 .6.4 1 1 1h2", "M5 17a2 2 0 1 0 4 0a2 2 0 1 0 -4 0", "M9 17h6", "M15 17a2 2 0 1 0 4 0a2 2 0 1 0 -4 0"],
    "banca": ["M3 22h18", "M6 18v-7", "M10 18v-7", "M14 18v-7", "M18 18v-7", "M12 2 20 7H4z"],
    "bebidas-cervezas": ["M17 11h1a3 3 0 0 1 0 6h-1", "M9 12v6", "M13 12v6", "M14 7.5c-1 0-1.44.5-3 .5s-2-.5-3-.5-1.72.5-2.5.5a2.5 2.5 0 0 1 0-5c.78 0 1.57.5 2.5.5S9.44 2 11 2s2 1.5 3 1.5 1.72-.5 2.5-.5a2.5 2.5 0 0 1 0 5c-.78 0-1.5-.5-2.5-.5Z", "M5 8v12a2 2 0 0 0 2 2h8a2 2 0 0 0 2-2V8"],
    "cajas-compensacion": ["M11 14h2a2 2 0 1 0 0-4h-3c-.6 0-1.1.2-1.4.6L3 16", "m7 20 1.6-1.4c.3-.4.8-.6 1.4-.6h4c1.1 0 2.1-.4 2.8-1.2l4.6-4.4a2 2 0 0 0-2.75-2.91l-4.2 3.9", "m2 15 6 6", "M19.5 8.5c.7-.7 1.5-1.6 1.5-2.7A2.73 2.73 0 0 0 16 4a2.78 2.78 0 0 0-5 1.8c0 1.2.8 2 1.5 2.8L16 12Z"],
    "carnes-avicola": ["M15.4 15.63a7.875 6 135 1 1 6.23-6.23 4.5 3.43 135 0 0-6.23 6.23", "m8.29 12.71-2.6 2.6a2.5 2.5 0 1 0-1.65 4.65A2.5 2.5 0 1 0 8.7 18.3l2.59-2.59"],
    "casinos-entretencion": ["M4 10h8a2 2 0 0 1 2 2v8a2 2 0 0 1 -2 2h-8a2 2 0 0 1 -2 -2v-8a2 2 0 0 1 2 -2z", "m17.92 14 3.5-3.5a2.24 2.24 0 0 0 0-3l-5-4.92a2.24 2.24 0 0 0-3 0L10 6", "M6 18h.01", "M10 14h.01", "M15 6h.01", "M18 9h.01"],
    "centros-comerciales": ["m2 7 4.41-4.41A2 2 0 0 1 7.83 2h8.34a2 2 0 0 1 1.42.59L22 7", "M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8", "M15 22v-4a2 2 0 0 0-2-2h-2a2 2 0 0 0-2 2v4", "M2 7h20", "M22 7v3a2 2 0 0 1-2 2a2.7 2.7 0 0 1-1.59-.63.7.7 0 0 0-.82 0A2.7 2.7 0 0 1 16 12a2.7 2.7 0 0 1-1.59-.63.7.7 0 0 0-.82 0A2.7 2.7 0 0 1 12 12a2.7 2.7 0 0 1-1.59-.63.7.7 0 0 0-.82 0A2.7 2.7 0 0 1 8 12a2.7 2.7 0 0 1-1.59-.63.7.7 0 0 0-.82 0A2.7 2.7 0 0 1 4 12a2 2 0 0 1-2-2V7"],
    "clinicas": ["M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z", "M12 8v8", "M8 12h8"],
    "clubes-futbol": ["M2 12a10 10 0 1 0 20 0a10 10 0 1 0 -20 0", "M12 7.5l4.3 3.1-1.6 5h-5.4l-1.6-5z", "M12 7.5V2", "m16.3 10.6 5.2-1.7", "m14.7 15.6 3.2 4.5", "m9.3 15.6-3.2 4.5", "m7.7 10.6-5.2-1.7"],
    "colegios": ["M4 10a4 4 0 0 1 4-4h8a4 4 0 0 1 4 4v10a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2Z", "M8 10h8", "M8 18h8", "M8 22v-6a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v6", "M9 6V4a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2"],
    "comida-rapida": ["M4 10.5a8 6 0 0 1 16 0z", "M9 7.5h.01", "M12 6.2h.01", "M15 7.5h.01", "M3 14c1.5 0 1.5-1 3-1s1.5 1 3 1 1.5-1 3-1 1.5 1 3 1 1.5-1 3-1 1.5 1 3 1", "M4 17.5h16v1a2.5 2.5 0 0 1-2.5 2.5h-11A2.5 2.5 0 0 1 4 18.5z"],
    "construccion": ["M3 21h7", "M6.5 21V3", "M3 6h18", "m6.5 3-3.5 3", "m6.5 3 11 3", "M17 6v7", "M15.25 13h3.5a0.75 0.75 0 0 1 0.75 0.75v2.5a0.75 0.75 0 0 1 -0.75 0.75h-3.5a0.75 0.75 0 0 1 -0.75 -0.75v-2.5a0.75 0.75 0 0 1 0.75 -0.75z"],
    "consultoras-auditoras": ["M2 3h20", "M21 3v11a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V3", "m7 21 5-5 5 5", "M8 12v-2", "M12 12V7", "M16 12V9"],
    "courier-logistica": ["M11 21.73a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73z", "M12 22V12", "M3.29 7 12 12l8.71-5", "m7.5 4.27 9 5.15"],
    "delivery": ["M3 17.5a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0 -5 0", "M16 17.5a2.5 2.5 0 1 0 5 0a2.5 2.5 0 1 0 -5 0", "M8 17.5h6.5l2-6", "M14.5 5.5h2l2 12", "M10 14h5.5", "M3.5 8h4.5a1 1 0 0 1 1 1v4a1 1 0 0 1 -1 1h-4.5a1 1 0 0 1 -1 -1v-4a1 1 0 0 1 1 -1z"],
    "deportes-calzado": ["M2 17V8.5a1 1 0 0 1 1-1h1.8a2.6 2.6 0 0 0 5.2 0h.6l2.9 4.6 5.8 1.4a3.5 3.5 0 0 1 2.7 3.4V17z", "M2 17v1.5a1 1 0 0 0 1 1h18a1 1 0 0 0 1-1V17", "M11 10.2H9", "M12.3 12.2h-2"],
    "distribucion-electrica": ["M12 2v20", "M2 5h20", "M3 3v2", "M7 3v2", "M17 3v2", "M21 3v2", "m19 5-7 7-7-7"],
    "ecommerce": ["M5 3h14a2 2 0 0 1 2 2v9a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2v-9a2 2 0 0 1 2 -2z", "M8 20h8", "M12 16v4", "M9 8.5h6l-.6 4a1 1 0 0 1-1 .9h-2.8a1 1 0 0 1-1-.9z", "M10.5 8.5V8a1.5 1.5 0 0 1 3 0v.5"],
    "educacion-tecnica": ["m12.99 6.74 1.93 3.44", "M19.136 12a10 10 0 0 1-14.271 0", "m21 21-2.16-3.84", "m3 21 8.02-14.26", "M10 5a2 2 0 1 0 4 0a2 2 0 1 0 -4 0"],
    "estaciones-servicio": ["M3 22h12", "M4 9h10", "M14 22V4a2 2 0 0 0-2-2H6a2 2 0 0 0-2 2v18", "M14 13h2a2 2 0 0 1 2 2v2a2 2 0 0 0 2 2a2 2 0 0 0 2-2V9.83a2 2 0 0 0-.59-1.42L18 5"],
    "estudios-abogados": ["m16 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z", "m2 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z", "M7 21h10", "M12 3v18", "M3 7h2c2 0 5-1 7-2 2 1 5 2 7 2h2"],
    "farmaceuticas": ["M14 2v6a2 2 0 0 0 .245.96l5.51 10.08A2 2 0 0 1 18 22H6a2 2 0 0 1-1.755-2.96l5.51-10.08A2 2 0 0 0 10 8V2", "M6.453 15h11.094", "M8.5 2h7"],
    "farmacias": ["m10.5 20.5 10-10a4.95 4.95 0 1 0-7-7l-10 10a4.95 4.95 0 1 0 7 7Z", "m8.5 8.5 7 7"],
    "fintech": ["M7.5 2h9a2.5 2.5 0 0 1 2.5 2.5v15a2.5 2.5 0 0 1 -2.5 2.5h-9a2.5 2.5 0 0 1 -2.5 -2.5v-15a2.5 2.5 0 0 1 2.5 -2.5z", "M11 18.5h2", "M9 8h6l-2-2", "M15 12.5H9l2 2"],
    "forestal-celulosa": ["M10 10v.2A3 3 0 0 1 8.9 16H5a3 3 0 0 1-1-5.8V10a3 3 0 0 1 6 0Z", "M7 16v6", "M13 19v3", "M12 19h8.3a1 1 0 0 0 .7-1.7L18 14h.3a1 1 0 0 0 .7-1.7L16 9h.2a1 1 0 0 0 .8-1.7L13 3l-1.4 1.5"],
    "gas": ["M8.5 14.5A2.5 2.5 0 0 0 11 12c0-1.38-.5-2-1-3-1.072-2.143-.224-4.054 2-6 .5 2.5 2 4.9 4 6.5 2 1.6 3 3.5 3 5.5a7 7 0 1 1-14 0c0-1.153.433-2.294 1-3a2.5 2.5 0 0 0 2.5 2.5z"],
    "generacion-electrica": ["M4 14a1 1 0 0 1-.78-1.63l9.9-10.2a.5.5 0 0 1 .86.46l-1.92 6.02A1 1 0 0 0 13 10h7a1 1 0 0 1 .78 1.63l-9.9 10.2a.5.5 0 0 1-.86-.46l1.92-6.02A1 1 0 0 0 11 14z"],
    "gestion-inversiones": ["M3 3v16a2 2 0 0 0 2 2h16", "m7 15 4-4 3 3 6-6", "M16 8h4v4"],
    "gimnasios": ["M6 6h1a1 1 0 0 1 1 1v10a1 1 0 0 1 -1 1h-1a1 1 0 0 1 -1 -1v-10a1 1 0 0 1 1 -1z", "M17 6h1a1 1 0 0 1 1 1v10a1 1 0 0 1 -1 1h-1a1 1 0 0 1 -1 -1v-10a1 1 0 0 1 1 -1z", "M8 12h8", "M2.5 9.5v5", "M21.5 9.5v5", "M2.5 12H5", "M19 12h2.5"],
    "gremios-asociaciones": ["m11 17 2 2a1 1 0 1 0 3-3", "m14 14 2.5 2.5a1 1 0 1 0 3-3l-3.88-3.88a3 3 0 0 0-4.24 0l-.88.88a1 1 0 1 1-3-3l2.81-2.81a5.79 5.79 0 0 1 7.06-.87l.47.28a2 2 0 0 0 1.42.25L21 4", "m21 3 1 11h-2", "M3 3 2 14l6.5 6.5a1 1 0 1 0 3-3", "M3 4h8"],
    "grupos-holdings": ["M17 16h4a1 1 0 0 1 1 1v4a1 1 0 0 1 -1 1h-4a1 1 0 0 1 -1 -1v-4a1 1 0 0 1 1 -1z", "M3 16h4a1 1 0 0 1 1 1v4a1 1 0 0 1 -1 1h-4a1 1 0 0 1 -1 -1v-4a1 1 0 0 1 1 -1z", "M10 2h4a1 1 0 0 1 1 1v4a1 1 0 0 1 -1 1h-4a1 1 0 0 1 -1 -1v-4a1 1 0 0 1 1 -1z", "M5 16v-3a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v3", "M12 12V8"],
    "hoteles-turismo": ["M2 4v16", "M2 8h18a2 2 0 0 1 2 2v10", "M2 17h20", "M6 8v9"],
    "inmobiliarias": ["M6 2h12a2 2 0 0 1 2 2v16a2 2 0 0 1 -2 2h-12a2 2 0 0 1 -2 -2v-16a2 2 0 0 1 2 -2z", "M9 22v-4h6v4", "M8 6h.01", "M16 6h.01", "M12 6h.01", "M12 10h.01", "M12 14h.01", "M16 10h.01", "M16 14h.01", "M8 10h.01", "M8 14h.01"],
    "isapres": ["M19 14c1.49-1.46 3-3.21 3-5.5A5.5 5.5 0 0 0 16.5 3c-1.76 0-3 .5-4.5 2-1.5-1.5-2.74-2-4.5-2A5.5 5.5 0 0 0 2 8.5c0 2.3 1.5 4.05 3 5.5l7 7Z", "M3.22 12H9.5l.5-1 2 4.5 2-7 1.5 3.5h5.27"],
    "lacteos": ["M8 2h8", "M9 2v2.789a4 4 0 0 1-.672 2.219l-.656.984A4 4 0 0 0 7 10.212V20a2 2 0 0 0 2 2h6a2 2 0 0 0 2-2v-9.789a4 4 0 0 0-.672-2.219l-.656-.984A4 4 0 0 1 15 4.788V2", "M7 15a6.472 6.472 0 0 1 5 0 6.47 6.47 0 0 0 5 0"],
    "medios-pago": ["M4 5h16a2 2 0 0 1 2 2v10a2 2 0 0 1 -2 2h-16a2 2 0 0 1 -2 -2v-10a2 2 0 0 1 2 -2z", "M2 10h20", "M6 15h4"],
    "mejoramiento-hogar": ["M4 2h12a2 2 0 0 1 2 2v2a2 2 0 0 1 -2 2h-12a2 2 0 0 1 -2 -2v-2a2 2 0 0 1 2 -2z", "M18 5h2a2 2 0 0 1 2 2v3a2 2 0 0 1-2 2h-8a2 2 0 0 0-2 2v2", "M9 16h2a1 1 0 0 1 1 1v4a1 1 0 0 1 -1 1h-2a1 1 0 0 1 -1 -1v-4a1 1 0 0 1 1 -1z"],
    "mineria": ["M14.531 12.469 6.619 20.38a1 1 0 1 1-3-3l7.912-7.912", "M15.686 4.314A12.5 12.5 0 0 0 5.461 2.958 1 1 0 0 0 5.58 4.71a22 22 0 0 1 6.318 3.393", "M17.7 3.7a1 1 0 0 0-1.4 0l-4.6 4.6a1 1 0 0 0 0 1.4l2.6 2.6a1 1 0 0 0 1.4 0l4.6-4.6a1 1 0 0 0 0-1.4z", "M19.686 8.314a12.501 12.501 0 0 1 1.356 10.225 1 1 0 0 1-1.751-.119 22 22 0 0 0-3.393-6.319"],
    "moda-vestuario": ["M20.38 3.46 16 2a4 4 0 0 1-8 0L3.62 3.46a2 2 0 0 0-1.34 2.23l.58 3.47a1 1 0 0 0 .99.84H6v10c0 1.1.9 2 2 2h8a2 2 0 0 0 2-2V10h2.15a1 1 0 0 0 .99-.84l.58-3.47a2 2 0 0 0-1.34-2.23z"],
    "movilidad-apps": ["M3 19a3 3 0 1 0 6 0a3 3 0 1 0 -6 0", "M9 19h8.5a3.5 3.5 0 0 0 0-7h-11a3.5 3.5 0 0 1 0-7H15", "M15 5a3 3 0 1 0 6 0a3 3 0 1 0 -6 0"],
    "mutuales-seguridad": ["M10 10V5a1 1 0 0 1 1-1h2a1 1 0 0 1 1 1v5", "M14 6a6 6 0 0 1 6 6v3", "M4 15v-3a6 6 0 0 1 6-6", "M3 15h18a1 1 0 0 1 1 1v2a1 1 0 0 1 -1 1h-18a1 1 0 0 1 -1 -1v-2a1 1 0 0 1 1 -1z"],
    "navieras": ["M2 14h20l-2.3 4.6a1 1 0 0 1-.9.4H5.2a1 1 0 0 1-.9-.4z", "M5 14v-4h5v4", "M10 14V7h5v7", "M15 14v-4h4v4", "M3 22c1.5 0 1.5-1 3-1s1.5 1 3 1 1.5-1 3-1 1.5 1 3 1 1.5-1 3-1 1.5 1 3 1"],
    "prensa": ["M15 18h-5", "M18 14h-8", "M4 22h16a2 2 0 0 0 2-2V4a2 2 0 0 0-2-2H8a2 2 0 0 0-2 2v16a2 2 0 0 1-4 0v-9a2 2 0 0 1 2-2h2", "M11 6h6a1 1 0 0 1 1 1v2a1 1 0 0 1 -1 1h-6a1 1 0 0 1 -1 -1v-2a1 1 0 0 1 1 -1z"],
    "radios": ["M5 8h14a2 2 0 0 1 2 2v9a2 2 0 0 1 -2 2h-14a2 2 0 0 1 -2 -2v-9a2 2 0 0 1 2 -2z", "M6 8 17 3", "M5.75 14.5a2.75 2.75 0 1 0 5.5 0a2.75 2.75 0 1 0 -5.5 0", "M15 12.5h3", "M15 16.5h3"],
    "sanitarias": ["M12 22a7 7 0 0 0 7-7c0-2-1-3.9-3-5.5s-3.5-4-4-6.5c-.5 2.5-2 4.9-4 6.5C6 11.1 5 13 5 15a7 7 0 0 0 7 7z", "M9 15.5a3 3 0 0 0 3 3"],
    "seguros": ["M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z", "m9 12 2 2 4-4"],
    "supermercados": ["M9 21a1 1 0 1 0-2 0 1 1 0 0 0 2 0z", "M20 21a1 1 0 1 0-2 0 1 1 0 0 0 2 0z", "M2.05 2.05h2l2.66 12.42a2 2 0 0 0 2 1.58h9.78a2 2 0 0 0 1.95-1.57l1.65-7.43H5.12"],
    "tecnologia-software": ["m18 16 4-4-4-4", "m6 8-4 4 4 4", "m14.5 4-5 16"],
    "telecomunicaciones": ["M4.9 16.1C1 12.2 1 5.8 4.9 1.9", "M7.8 4.7a6.14 6.14 0 0 0-.8 7.5", "M10 9a2 2 0 1 0 4 0a2 2 0 1 0-4 0", "M16.2 4.8c2 2 2.26 5.11.8 7.47", "M19.1 1.9a9.96 9.96 0 0 1 0 14.1", "M9.5 18h5", "m8 22 4-11 4 11"],
    "television": ["M4 7h16a2 2 0 0 1 2 2v11a2 2 0 0 1 -2 2h-16a2 2 0 0 1 -2 -2v-11a2 2 0 0 1 2 -2z", "m17 2-5 5-5-5"],
    "tiendas-departamento": ["M6 2 3 6v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2V6l-3-4Z", "M3 6h18", "M16 10a4 4 0 0 1-8 0"],
    "transmision-electrica": ["M7 22 12 2l5 20", "M4 7h16", "M6 12h12", "M8.5 17h7", "M4 7v2.5", "M20 7v2.5", "M6 12v2.5", "M18 12v2.5"],
    "transporte-pasajeros": ["M8 6v6", "M15 6v6", "M2 12h19.6", "M18 18h3s.5-1.7.8-2.8c.1-.4.2-.8.2-1.2 0-.4-.1-.8-.2-1.2l-1.4-5C20.1 6.8 19.1 6 18 6H4a2 2 0 0 0-2 2v10h3", "M5 18a2 2 0 1 0 4 0a2 2 0 1 0 -4 0", "M9 18h5", "M14 18a2 2 0 1 0 4 0a2 2 0 1 0 -4 0"],
    "universidades": ["M21.42 10.922a1 1 0 0 0-.019-1.838L12.83 5.18a2 2 0 0 0-1.66 0L2.6 9.08a1 1 0 0 0 0 1.832l8.57 3.908a2 2 0 0 0 1.66 0z", "M22 10v6", "M6 12.5V16a6 3 0 0 0 12 0v-3.5"],
    "vinos": ["M8 22h8", "M7 10h10", "M12 15v7", "M12 15a5 5 0 0 0 5-5c0-2-.5-4-2-8H9c-1.5 4-2 6-2 8a5 5 0 0 0 5 5Z"],
  };
  /* Un rubro retirado de la medición anterior lleva el ícono de su sucesor. */
  ICONOS["combustibles-gas"] = ICONOS["estaciones-servicio"];
  ICONOS["fintech-pagos"] = ICONOS["medios-pago"];
  ICONOS["energia-electrica"] = ICONOS["generacion-electrica"];
  const ICONO_GENERICO = ["M4 4h6v6H4z", "M14 4h6v6h-6z", "M4 14h6v6H4z", "M14 14h6v6h-6z"];
  const LUPA = ["M10.5 4a6.5 6.5 0 1 0 0 13 6.5 6.5 0 0 0 0-13Z", "m20 20-4.9-4.9"];
  function icono(trazos, clase) {
    const caja = el("span", clase);
    caja.setAttribute("aria-hidden", "true");
    const s = svg("svg", { viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": "1.75",
      "stroke-linecap": "round", "stroke-linejoin": "round", focusable: "false" });
    for (const d of trazos) s.append(svg("path", { d }));
    caja.append(s);
    return caja;
  }
  const iconoDeRubro = (cid) => icono(ICONOS[cid] || ICONO_GENERICO, "cg-icono");

  /* En la entrada interna (modo interno) la lista es una grilla compacta y
   * la portada nombra la medición. Lo decide el servidor (`PANEL_INTERNO`). */
  const interno = () => typeof window !== "undefined" && window.PANEL_INTERNO === true;
  /* Las marcas de publicación de la grilla interna y su rótulo en la leyenda. */
  const MARCAS_DE_PUBLICACION = { publicado: "Publicado", candidato: "Candidato a publicar" };
  /* La leyenda chica sobre la grilla: una muestra por cada marca que aparece. */
  function leyendaDePublicacion(cats) {
    const hay = new Set(cats.map((c) => c.publicacion));
    const tipos = Object.keys(MARCAS_DE_PUBLICACION).filter((k) => hay.has(k));
    if (!tipos.length) return null;
    const ley = el("ul", "cg-marcas");
    ley.setAttribute("aria-label", "Leyenda");
    for (const k of tipos) {
      const li = el("li", "cg-marca-item");
      const muestra = el("span", `cg-muestra cg-${k}`);
      muestra.setAttribute("aria-hidden", "true");
      li.append(muestra, MARCAS_DE_PUBLICACION[k]);
      ley.append(li);
    }
    return ley;
  }
  const MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
    "septiembre", "octubre", "noviembre", "diciembre"];
  /* «noviembre 2026» del prefijo de la medición (`/m/2026-11`), o `null`. */
  function nombreDeMedicion() {
    const m = /^\/m\/(\d{4})-(\d{2})$/.exec((typeof window !== "undefined" && window.PANEL_BASE) || "");
    const mes = m ? MESES[Number(m[2]) - 1] : null;
    return mes ? `${mes} ${m[1]}` : null;
  }

  /* ── La lista de rubros ────────────────────────────────────────────────
   * Portada, buscador (por rubro o por marca) y los rubros de la A a la Z.
   * Primer clic en una fila: queda marcada. Segundo clic en la misma fila, o
   * «Ver más»: entra al rubro. Con el teclado, Enter sobre «Ver más» entra. */
  function pintar(v, datos, alElegir, admin) {
    const cats = ((datos && datos.categorias) || []).slice().sort(porNombre);
    const raiz = el("div", "cg");

    const portada = el("section", "cg-portada");
    const texto = el("div", "cg-portada-texto");
    const totalMarcas = new Set(cats.flatMap((c) => c.marcas.map((m) => m.brand_id))).size;
    const h = el("h2", "cg-titulo");
    /* El universo medido lo cuenta el servidor (`universo`: marcas con
     * categoría y sus rubros). Sin ese dato no se escribe ninguna cifra. */
    const u = datos && datos.universo;
    const contable = (n) => Number.isInteger(n) && n > 0;
    /* En el teléfono va en cuatro líneas fijas: `.cg-br-movil` solo corta
     * ahí y cada `.cg-tl` no se parte. */
    if (u && contable(u.marcas) && contable(u.rubros)) {
      const cuenta = (n, uno, varios) => `${n.toLocaleString("es-CL")} ${n === 1 ? uno : varios}`;
      h.append(el("span", "cg-tl", `Medimos ${cuenta(u.marcas, "marca", "marcas")}`), el("br", "cg-br-movil"), " ",
        el("span", "cg-tl", `en ${cuenta(u.rubros, "rubro", "rubros")}.`), el("br", "cg-br-desk"), " ");
    }
    const lila = el("span", "cg-lila");
    /* El panel de un paquete de datos describe lo que el paquete trae: sin
     * «primeros datos», sin «el resto llegará» y sin el aviso de la versión. */
    const paquete = !interno() && datos && datos.paquete === true;
    const medicion = interno() ? nombreDeMedicion() : null;
    if (interno()) {
      if (medicion) lila.append(el("span", "cg-tl", `Medición de ${medicion}.`));
    } else if (!paquete) {
      lila.append(el("span", "cg-tl", "Los primeros datos"), el("br", "cg-br-movil"), " ", el("span", "cg-tl", "ya están aquí."));
    }
    if ((!interno() && !paquete) || medicion) h.append(lila);
    const bajada = el("p", "cg-bajada");
    const vienen = el("span", "cg-vienen",
      `Empezamos con ${totalMarcas} ${totalMarcas === 1 ? "marca" : "marcas"} en ${cats.length} ${cats.length === 1 ? "rubro" : "rubros"}. El resto llegará muy pronto.`);
    /* El espacio separa las frases cuando van seguidas (teléfono). */
    const trae = el("span", "cg-vienen",
      `Este paquete trae ${totalMarcas} ${totalMarcas === 1 ? "marca" : "marcas"} en ${cats.length} ${cats.length === 1 ? "rubro" : "rubros"}.`);
    if (paquete) bajada.append(trae, " ");
    else if (!interno()) bajada.append(vienen, " ");
    bajada.append("Selecciona un rubro para ver cómo se ordenan sus marcas en ",
      el("b", "cg-dim", "visibilidad"), ", ", el("b", "cg-dim", "confiabilidad"), " y ", el("b", "cg-dim", nombreRec(datos).toLowerCase()), ".");
    /* Va como una frase más, con la letra de la bajada: sin insignia. */
    const beta = el("p", "cg-bajada cg-beta",
      "Esta herramienta está en versión beta e irá incorporando actualizaciones en el tiempo.");
    texto.append(h, bajada);
    if (!interno() && !paquete) texto.append(beta);
    portada.append(texto);

    const controles = el("div", "cg-controles");
    const grupoBuscar = el("div", "cg-grupo cg-grupo-buscar");
    const lab = el("label", "cg-rotulo", "Buscar");
    lab.htmlFor = "cg-buscar";
    const buscar = el("input", "cg-buscar");
    buscar.type = "search"; buscar.id = "cg-buscar"; buscar.placeholder = "Rubro o marca";
    buscar.autocomplete = "off";
    buscar.value = estado.buscar;
    buscar.addEventListener("input", () => { estado.buscar = buscar.value; actualizar(); });
    grupoBuscar.append(lab, buscar);
    controles.append(grupoBuscar);

    const pie = el("div", "cg-leyenda");
    const conteo = el("p", "cg-conteo");
    conteo.setAttribute("aria-live", "polite");
    pie.append(conteo);
    /* En el panel interno, una leyenda chica para las tarjetas marcadas y,
     * para Administración, el botón de pasar a producción a su derecha. */
    const editable = interno() && !!admin;
    let marcas = interno() ? leyendaDePublicacion(cats) : null;
    const barra = editable ? el("div", "cg-barra-pub") : null;
    const hueco = el("span", "cg-marcas-hueco");
    const aviso = el("p", "cg-pub-aviso");
    aviso.setAttribute("role", "status");
    const aProduccion = el("button", "cg-a-produccion");
    aProduccion.type = "button";
    aProduccion.setAttribute("aria-haspopup", "dialog");
    const candidatos = () => cats.filter((c) => c.publicacion === "candidato");
    /* ── «Pasar a producción» (Administración) ─────────────────────────
     *
     * El botón de la barra lleva el trámite:
     *   inicial     «Preparar para pasar a producción»: pide la revisión de
     *               qué habría que copiar. La calcula un proceso aparte en
     *               unos minutos.
     *   preparando  deshabilitado, con un indicador de carga.
     *   listo       verde, con ícono de advertencia: «Pasar a producción».
     *               Abre la advertencia; confirmar publica exactamente lo
     *               revisado.
     *   pasando     deshabilitado, con indicador, hasta que se ve publicado.
     * Si algo cambió (otros candidatos, o la revisión ya no sirve), vuelve a
     * «inicial». Una tarjeta publicada ofrece «Despublicar», con su propia
     * advertencia. */
    const CADA = 5000;
    const nombresDe = (ids) => (ids || []).map((id) => (cats.find((c) => c.category_id === id) || { nombre: id }).nombre);
    const idsCandidatos = () => candidatos().map((c) => c.category_id).sort();
    const mismos = (a, b) => JSON.stringify([...(a || [])].sort()) === JSON.stringify([...(b || [])].sort());
    const AVISO_PUBLICO = "Si pasas estos rubros a producción, serán visibles públicamente en segunlaia.mi-dominio.example y los podrá ver cualquier persona.";
    const RESUMEN = [
      ["respuestas", "respuesta", "respuestas"], ["menciones", "mención", "menciones"],
      ["juicios", "juicio de los evaluadores", "juicios de los evaluadores"],
      ["puntajes", "puntaje", "puntajes"], ["decisiones", "decisión del equipo", "decisiones del equipo"],
      ["fuentes_oficiales", "fuente oficial", "fuentes oficiales"],
      ["ajustes_del_resumen", "ajuste del resumen", "ajustes del resumen"], ["logos", "logo", "logos"],
    ];
    const pub = { fase: "inicial", sid: null, plan: null, rubros: [], desde: 0 };
    let temporizador = null;
    /* Sin un latido reciente del promotor, nadie tomaría la solicitud: no se
     * ofrece pasar a producción ni despublicar. */
    const activo = !!(admin && admin.promotorActivo);
    const TOPE = (admin && admin.topeMs) || 1200000;
    const NO_RESPONDIO = "El proceso de publicación no respondió.";

    function decir(texto, malo) {
      aviso.textContent = texto || "";
      aviso.classList.toggle("malo", !!malo);
    }
    const cargando = () => {
      const c = el("span", "cg-cargando");
      c.setAttribute("aria-hidden", "true");
      return c;
    };
    const advertencia = () => {
      const i = el("span", "cg-advertencia", "⚠");
      i.setAttribute("aria-hidden", "true");
      return i;
    };

    function refrescarBarra() {
      if (!barra) return;
      const nueva = leyendaDePublicacion(cats);
      (marcas || hueco).replaceWith(nueva || hueco);
      marcas = nueva;
      aProduccion.classList.toggle("cg-listo", pub.fase === "listo");
      aProduccion.setAttribute("aria-busy", String(pub.fase === "preparando" || pub.fase === "pasando"));
      aProduccion.title = "";
      if (!activo) {
        aProduccion.replaceChildren("Pasar a producción no está disponible todavía");
        aProduccion.disabled = true;
        return;
      }
      if (pub.fase === "preparando") {
        aProduccion.replaceChildren(cargando(), "Preparando…");
        aProduccion.disabled = true;
      } else if (pub.fase === "listo") {
        aProduccion.replaceChildren(advertencia(), "Pasar a producción");
        aProduccion.disabled = false;
      } else if (pub.fase === "pasando") {
        aProduccion.replaceChildren(cargando(), "Pasando a producción…");
        aProduccion.disabled = true;
      } else {
        const n = candidatos().length;
        aProduccion.replaceChildren("Preparar para pasar a producción", el("span", "cg-a-produccion-n", String(n)));
        aProduccion.disabled = n === 0;
        aProduccion.title = n === 0 ? "No hay rubros candidatos." : "";
      }
    }

    function aInicial(texto, malo) {
      clearTimeout(temporizador);
      Object.assign(pub, { fase: "inicial", sid: null, plan: null, rubros: [], desde: 0 });
      if (texto !== undefined) decir(texto, malo);
      refrescarBarra();
    }

    /* Vuelve a preguntar por la solicitud `sid` en `CADA` ms. Si desde
     * `desde` pasó el tope sin que llegue a su fin, `alAgotar`. */
    function esperar(sid, alLlegar, desde, alAgotar) {
      clearTimeout(temporizador);
      temporizador = setTimeout(async () => {
        if (!lista.isConnected) return;   // otra vista: se deja de preguntar
        if (Date.now() - desde > TOPE) { alAgotar(); return; }
        try { alLlegar(await admin.ver(sid)); }
        catch { esperar(sid, alLlegar, desde, alAgotar); }
      }, CADA);
    }
    /* La espera de «preparando» o «pasando» se agotó: se descarta si el
     * promotor todavía no la tomó (si la tomó, el descarte falla y no pasa
     * nada) y se vuelve al inicio. */
    function agotada() {
      if (pub.sid) admin.descartar(pub.sid).catch(() => {});
      aInicial(NO_RESPONDIO, true);
    }
    /* Pasa a la fase `f`; el reloj del tope corre desde que cambió de fase. */
    function aFase(f) {
      if (pub.fase !== f || !pub.desde) pub.desde = Date.now();
      pub.fase = f;
    }

    /* Lo que dice la solicitud, en el botón. */
    function seguir(s) {
      const e = s && s.estado;
      if (e === "seco_pedido" || e === "seco_en_curso") {
        aFase("preparando");
      } else if (e === "seco_listo") {
        const plan = s.plan || {};
        if (plan.listo && mismos(s.rubros, idsCandidatos())) {
          Object.assign(pub, { fase: "listo", plan, rubros: s.rubros || [] });
          decir("Listo para pasar a producción.");
          refrescarBarra();
          return;   // espera a que Administración confirme
        }
        if (pub.sid) admin.descartar(pub.sid).catch(() => {});
        aInicial("Los candidatos cambiaron desde que se preparó. Prepara de nuevo.", true);
        return;
      } else if (e === "confirmada" || e === "en_curso") {
        aFase("pasando");
      } else if (e === "publicada") {
        clearTimeout(temporizador);
        decir(`Listo: ${nombresDe(s.rubros).join(", ")} ya se ve en segunlaia.mi-dominio.example.`);
        admin.recargar();
        return;
      } else if (e === "detenida" || e === "fallida") {
        const cortes = (s.plan && s.plan.cortes) || [];
        aInicial(`No se pasó a producción. ${cortes.length ? cortes.join(" ") : (s.motivo || "")}`.trim(), true);
        return;
      } else {
        aInicial();
        return;
      }
      refrescarBarra();
      esperar(pub.sid, seguir, pub.desde, agotada);
    }

    async function preparar() {
      aFase("preparando");
      decir("Preparando: se revisa qué habría que copiar a producción. Puede tardar unos minutos.");
      refrescarBarra();
      try {
        const r = await admin.solicitar();
        pub.sid = r && r.solicitud && r.solicitud.id;
        esperar(pub.sid, seguir, pub.desde, agotada);
      } catch (err) {
        aInicial((err && err.message) || "No se pudo preparar.", true);
      }
    }

    /* Un modal de advertencia: `partes` entre el título y los botones. */
    function advertir({ titulo, partes, si, alConfirmar }) {
      const dlg = el("dialog", "cg-dlg");
      dlg.setAttribute("aria-labelledby", "cg-dlg-titulo");
      const tit = el("h2", "cg-dlg-titulo", titulo);
      tit.id = "cg-dlg-titulo";
      const error = el("p", "cg-dlg-error");
      error.setAttribute("role", "alert");
      const botones = el("div", "cg-dlg-botones");
      const cancelar = el("button", "cg-dlg-cancelar", "Cancelar");
      cancelar.type = "button";
      const ok = el("button", "cg-dlg-si", si);
      ok.type = "button";
      botones.append(cancelar, ok);
      dlg.append(tit, ...partes, error, botones);
      const cerrar = () => { dlg.close(); dlg.remove(); };
      cancelar.addEventListener("click", cerrar);
      dlg.addEventListener("cancel", (e) => { e.preventDefault(); if (!ok.disabled) cerrar(); });
      ok.addEventListener("click", async () => {
        ok.disabled = true; cancelar.disabled = true;
        ok.textContent = "Enviando…";
        error.textContent = "";
        try { await alConfirmar(); cerrar(); }
        catch (err) {
          if (err && err.cerrar) { cerrar(); return; }
          error.textContent = (err && err.message) || "No se pudo enviar.";
          ok.disabled = false; cancelar.disabled = false;
          ok.textContent = si;
        }
      });
      document.body.append(dlg);
      if (typeof dlg.showModal === "function") dlg.showModal(); else dlg.setAttribute("open", "");
      cancelar.focus();
    }

    function confirmarProduccion() {
      const nombres = nombresDe(pub.rubros).sort((a, b) => a.localeCompare(b, "es"));
      const ul = el("ul", "cg-dlg-lista");
      for (const n of nombres) ul.append(el("li", null, n));
      const partes = [el("p", "cg-dlg-texto", `Se publicarán ${nombres.length} ${nombres.length === 1 ? "rubro" : "rubros"}:`), ul];
      const res = el("ul", "cg-dlg-resumen");
      for (const [k, uno, varios] of RESUMEN) {
        const n = Number(((pub.plan || {}).resumen || {})[k] || 0);
        if (n > 0) res.append(el("li", null, `${n.toLocaleString("es-CL")} ${n === 1 ? uno : varios}`));
      }
      partes.push(el("p", "cg-dlg-texto cg-dlg-nota", res.children.length
        ? "Se copiará a producción:" : "Producción ya tiene todos los datos: solo se mostrarán los rubros."));
      if (res.children.length) partes.push(res);
      for (const a of (pub.plan || {}).avisos || []) partes.push(el("p", "cg-dlg-texto cg-dlg-nota", a));
      partes.push(el("p", "cg-dlg-texto cg-dlg-publico", AVISO_PUBLICO));
      advertir({
        titulo: "¿Seguro que quieres pasar a producción los rubros candidatos?",
        partes, si: "Sí, pasar a producción",
        alConfirmar: async () => {
          let s;
          try {
            s = await admin.confirmar(pub.sid, (pub.plan || {}).huella);
          } catch (err) {
            /* La revisión ya no sirve (cambió algo): de vuelta al inicio. */
            if (pub.sid) admin.descartar(pub.sid).catch(() => {});
            aInicial((err && err.message) || "No se pudo pasar a producción.", true);
            throw Object.assign(err || new Error(), { cerrar: true });
          }
          decir("Pasando a producción…");
          seguir(s);
        },
      });
    }

    function confirmarDespublicar(f, chip) {
      const c = f.c;
      advertir({
        titulo: `¿Seguro que quieres despublicar «${c.nombre}»?`,
        partes: [el("p", "cg-dlg-texto cg-dlg-publico",
          "El rubro dejará de verse públicamente en segunlaia.mi-dominio.example. No se borra ningún dato.")],
        si: "Sí, despublicar",
        alConfirmar: async () => {
          const r = await admin.despublicar(c.category_id);
          const sid = r && r.solicitud && r.solicitud.id;
          chip.disabled = true;
          chip.replaceChildren(cargando(), "Despublicando…");
          decir(`Despublicando ${c.nombre}…`);
          const desde = Date.now();
          const alAgotar = () => {
            admin.descartar(sid).catch(() => {});
            decir(`${NO_RESPONDIO} ${c.nombre} sigue publicado.`, true);
            chip.disabled = false;
            chip.replaceChildren("Despublicar");
          };
          const alLlegar = (s) => {
            const e = s && s.estado;
            if (e === "despublicada") {
              decir(`Listo: ${c.nombre} ya no se ve en segunlaia.mi-dominio.example.`);
              admin.recargar();
              return;
            }
            if (e === "detenida" || e === "fallida") {
              decir(`No se despublicó ${c.nombre}. ${s.motivo || ""}`.trim(), true);
              chip.disabled = false;
              chip.replaceChildren("Despublicar");
              return;
            }
            esperar(sid, alLlegar, desde, alAgotar);
          };
          esperar(sid, alLlegar, desde, alAgotar);
        },
      });
    }

    if (barra) {
      barra.append(marcas || hueco, aProduccion, aviso);
      aProduccion.addEventListener("click", () => {
        if (!activo) return;
        if (pub.fase === "listo") confirmarProduccion();
        else if (pub.fase === "inicial") preparar();
      });
    }

    /* Pinta una tarjeta como candidata o no (las publicadas no cambian). */
    function pintarCandidato(f, es) {
      if (f.c.publicacion === "publicado") return;
      if (es) f.c.publicacion = "candidato";
      else delete f.c.publicacion;
      f.fila.classList.toggle("cg-candidato", es);
      if (es) f.fila.dataset.publicacion = "candidato";
      else delete f.fila.dataset.publicacion;
      if (f.chip && !f.chip.disabled) textoDelChip(f, f.chip);
    }
    /* La respuesta trae la lista completa de candidatos: con ella se pone al
     * día TODA la grilla, no solo la tarjeta tocada (otra persona, u otra
     * versión del servicio, pudo cambiarla desde que se cargó la página). */
    function sincronizar(ids) {
      if (!Array.isArray(ids)) return;
      const vigentes = new Set(ids);
      for (const g of filas) pintarCandidato(g, vigentes.has(g.c.category_id));
    }

    /* Marca o quita un candidato y lo pinta con lo que respondió el servidor. */
    async function alternar(f, boton) {
      const quiere = f.c.publicacion !== "candidato";
      boton.disabled = true;
      boton.textContent = "Guardando…";
      try {
        const r = await admin.alternar(f.c.category_id, quiere);
        pintarCandidato(f, !!(r && r.publicacion === "candidato"));
        sincronizar(r && r.candidatos);
        aviso.textContent = f.c.publicacion === "candidato"
          ? `${f.c.nombre} quedó como candidato a publicar.`
          : `${f.c.nombre} ya no es candidato a publicar.`;
        aviso.classList.remove("malo");
        /* Otros candidatos: lo preparado ya no sirve. */
        if (pub.sid && (pub.fase === "preparando" || pub.fase === "listo")) {
          admin.descartar(pub.sid).catch(() => {});
          aInicial(`${aviso.textContent} Cambiaron los candidatos: prepara de nuevo.`);
        }
        refrescarBarra();
      } catch (err) {
        aviso.textContent = (err && err.message) || "No se pudo guardar el cambio.";
        aviso.classList.add("malo");
      }
      boton.disabled = false;
      textoDelChip(f, boton);
    }
    function textoDelChip(f, boton) {
      const es = f.c.publicacion === "candidato";
      boton.textContent = es ? "Quitar de candidatos" : "Marcar como candidato";
      boton.setAttribute("aria-label", es ? `Quitar ${f.c.nombre} de los candidatos a publicar`
        : `Marcar ${f.c.nombre} como candidato a publicar`);
    }

    const lista = el("ol", "cg-lista");
    const sinResultados = el("p", "cg-sin", "Ningún rubro ni marca coincide con la búsqueda.");
    sinResultados.hidden = true;

    let marcada = null;
    /* Deja elegida la tarjeta `cid` (o ninguna, con `null`). */
    function marcar(cid) {
      marcada = cid;
      if (cid !== null) lista.classList.remove("cg-soltada");
      for (const f of filas) {
        f.li.classList.toggle("marcada", f.c.category_id === marcada);
        f.fila.classList.toggle("marcada", f.c.category_id === marcada);
        f.fila.setAttribute("aria-pressed", String(f.c.category_id === marcada));
      }
    }
    /* Escape o un clic fuera de las tarjetas suelta la elegida. Los oyentes
     * de la grilla anterior se cortan; si esta ya no está en pantalla, no
     * hacen nada. */
    if (estado.oyentes) estado.oyentes.abort();
    const oyentes = typeof AbortController === "function" ? new AbortController() : null;
    estado.oyentes = oyentes;
    const conSenal = oyentes ? { signal: oyentes.signal } : undefined;
    const soltar = () => { if (marcada !== null && raiz.isConnected) marcar(null); };
    if (typeof document !== "undefined") {
      /* Con Escape el foco queda en la tarjeta: su botón (que el teclado ve
       * al enfocarla) se esconde también, hasta que el foco se mueva. */
      document.addEventListener("keydown", (e) => {
        if (e.key !== "Escape" || !raiz.isConnected) return;
        soltar();
        lista.classList.add("cg-soltada");
      }, conSenal);
      lista.addEventListener("focusin", () => lista.classList.remove("cg-soltada"));
      document.addEventListener("click", (e) => {
        if (!(e.target && e.target.closest && e.target.closest(".cg-item, dialog"))) soltar();
      }, conSenal);
    }
    const filas = cats.map((c) => {
      const li = el("li", "cg-item");
      const fila = el("button", "cg-fila");
      fila.type = "button";
      const ver = el("span", "cg-ver");
      ver.append(el("span", "cg-ver-palabras", "Ver más"), el("span", "cg-ver-flecha", "→"));
      if (interno()) {
        /* Compacta: el nombre y cuántas marcas tiene, como en el resto de la entrada interna. */
        const t = el("span", "cg-t");
        const n = new Set(c.marcas.map((m) => m.brand_id)).size;
        t.append(el("span", "cg-nombre", c.nombre), el("small", "cg-cuantas", `${n} ${n === 1 ? "marca" : "marcas"}`));
        fila.append(iconoDeRubro(c.category_id), t, ver);
        /* Publicado o candidato a publicar: lo dice el servidor (`publicacion`). */
        if (MARCAS_DE_PUBLICACION[c.publicacion]) {
          fila.classList.add(`cg-${c.publicacion}`);
          fila.dataset.publicacion = c.publicacion;
        }
      } else {
        fila.append(iconoDeRubro(c.category_id), el("span", "cg-nombre", c.nombre), ver);
      }
      fila.setAttribute("aria-label", `${c.nombre}. Ver más`);
      fila.dataset.categoria = c.category_id;
      fila.addEventListener("click", (e) => {
        /* Con el teclado (detail 0) se entra de una: no hay un «primer clic». */
        if (e.detail === 0 || e.target.closest(".cg-ver") || marcada === c.category_id) { alElegir(c.category_id); return; }
        marcar(c.category_id);
      });
      li.append(fila);
      const f = { c, li, fila };
      /* Administración: en la tarjeta elegida de un rubro no publicado, el
       * botón de marcarlo o quitarlo como candidato (va al lado del botón de
       * la tarjeta, no dentro). */
      if (editable && c.publicacion !== "publicado") {
        const chip = el("button", "cg-cand-accion");
        chip.type = "button";
        f.chip = chip;
        textoDelChip(f, chip);
        chip.addEventListener("click", () => alternar(f, chip));
        li.append(chip);
      } else if (editable && activo) {
        /* Un rubro publicado: despublicarlo (con su advertencia). */
        const chip = el("button", "cg-cand-accion cg-despub-accion", "Despublicar");
        chip.type = "button";
        chip.setAttribute("aria-label", `Despublicar ${c.nombre}`);
        chip.addEventListener("click", () => {
          if (pub.fase !== "inicial") { decir("Hay un paso a producción en curso. Espera a que termine.", true); return; }
          confirmarDespublicar(f, chip);
        });
        li.append(chip);
      }
      lista.append(li);
      return f;
    });

    function actualizar() {
      const q = sinTildes(estado.buscar.trim());
      const antes = new Map();
      if (!sinMovimiento()) for (const f of filas) if (!f.li.hidden && f.li.isConnected) antes.set(f.c.category_id, f.li.getBoundingClientRect().top);
      let visibles = 0;
      for (const f of filas) {
        const ve = !q || sinTildes(f.c.nombre).includes(q) || f.c.marcas.some((m) => sinTildes(m.nombre).includes(q));
        f.li.hidden = !ve;
        if (ve) visibles++;
      }
      conteo.textContent = q ? `${visibles} de ${cats.length} rubros coinciden con «${estado.buscar.trim()}»` : "";
      sinResultados.hidden = visibles > 0;
      pronto.hidden = !!q || interno();
      for (const f of filas) {
        if (f.li.hidden || !antes.has(f.c.category_id) || typeof f.li.animate !== "function") continue;
        const dy = antes.get(f.c.category_id) - f.li.getBoundingClientRect().top;
        if (Math.abs(dy) >= 1) f.li.animate([{ transform: `translateY(${dy}px)` }, { transform: "none" }],
          { duration: 520, easing: "cubic-bezier(.2,.7,.2,1)" });
      }
    }

    /* Al final de la lista: dos filas vacías que se desvanecen y un rótulo «Próximamente más».
     * Las filas son puro marco (ni se enfocan ni se pulsan) y quedan fuera de la lectura. */
    const pronto = el("div", "cg-pronto");
    const vacias = el("div", "cg-pronto-filas");
    vacias.setAttribute("aria-hidden", "true");
    for (let i = 0; i < 2; i++) {
      const vacia = el("div", "cg-fila cg-fila-vacia");
      vacia.append(el("span", "cg-icono"), el("span", "cg-nombre-vacio"), el("span", "cg-ver cg-ver-vacio"));
      vacias.append(vacia);
    }
    pronto.append(vacias, el("p", "cg-pronto-rotulo", "Próximamente más"));

    const sobreLaGrilla = barra ? [barra] : (marcas ? [marcas] : []);
    raiz.append(portada, controles, pie, ...sobreLaGrilla, lista, pronto, sinResultados);
    refrescarBarra();
    v.replaceChildren(raiz);
    /* Retomar lo que quedó en curso antes de recargar la página. */
    const viva = editable && activo && admin.viva;
    if (viva && (viva.accion || "publicar") === "publicar") {
      pub.sid = viva.id;
      seguir(viva);
    } else if (viva) {
      decir(`Despublicando ${nombresDe(viva.rubros).join(", ")}…`);
      const desde = Date.now();
      const alAgotar = () => { admin.descartar(viva.id).catch(() => {}); decir(NO_RESPONDIO, true); };
      const alLlegar = (s) => (s && s.estado === "despublicada" ? admin.recargar()
        : s && (s.estado === "detenida" || s.estado === "fallida") ? decir(s.motivo || "No se despublicó.", true)
          : esperar(viva.id, alLlegar, desde, alAgotar));
      esperar(viva.id, alLlegar, desde, alAgotar);
    }
    if (!cats.length) {
      pronto.hidden = true;
      sinResultados.textContent = "Todavía no hay rubros medidos.";
      sinResultados.hidden = false;
      return;
    }
    actualizar();
  }

  /* ── El desglose de un rubro ───────────────────────────────────────────
   * Tres rankings lado a lado, cada uno de mejor a peor, y un buscador de
   * marcas. Elegir una marca la destaca en los tres y abre un panel flotante
   * con sus tres puestos y «Ver más». Segundo clic sobre la misma: entra. */
  /* El nombre de la Recomendación lo pone el servidor (`nombres_de_dimension`,
   * de su mapa de dimensiones), como en la ficha; sin él, la palabra corta. */
  const nombreRec = (datos) => ((datos && datos.nombres_de_dimension) || {}).recomendacion || "Recomendación";
  const columnas = (datos) => [
    { id: "visibilidad", nombre: "Visibilidad", signo: false, ayuda: "Qué tanto la nombran las IA. De 0 a 100." },
    { id: "confiabilidad", nombre: "Confiabilidad", signo: true, ayuda: "Si la mencionan más en tono positivo que negativo. De −100 a +100." },
    { id: "recomendacion", nombre: nombreRec(datos), corto: "Recomendación", signo: true, ayuda: "Si la recomiendan más de lo que la desaconsejan. De −100 a +100." },
  ];

  /* El nombre corto de la columna en el resumen del teléfono, con un guion
   * opcional (U+00AD): en una columna angosta se parte en sílaba
   * («RECOMEN-DACIÓN») en vez de cortarse en el borde. */
  const PARTES = { Visibilidad: "Visibi\u00ADlidad", Confiabilidad: "Confia\u00ADbilidad", "Recomendación": "Recomen\u00ADdación" };
  const partible = (txt) => PARTES[txt] || txt;

  /* El laurel de los tres primeros puestos: plano, del color del texto. */
  function laurel() {
    const s = svg("svg", { viewBox: "0 0 40 40", "aria-hidden": "true", focusable: "false", class: "cg-laurel" });
    const X = [12.5, 8.8, 6.9, 7.2], Y = [34, 30, 24, 17];
    for (const lado of [-1, 1]) {
      s.append(svg("path", { d: lado < 0 ? "M17 35 C8 31 5 22 9 12" : "M23 35 C32 31 35 22 31 12",
        fill: "none", stroke: "currentColor", "stroke-width": "1.6", "stroke-linecap": "round" }));
      Y.forEach((y, i) => {
        const x = lado < 0 ? X[i] : 40 - X[i];
        const giro = lado < 0 ? [-70, -45, -20, 5][i] : [70, 45, 20, -5][i];
        s.append(svg("ellipse", { cx: x, cy: y - 1, rx: "1.9", ry: "3.6", fill: "currentColor", transform: `rotate(${giro} ${x} ${y - 1})` }));
      });
    }
    return s;
  }
  function puesto(k) {
    const n = el("span", "cg-puesto");
    if (k <= 3) n.append(laurel());
    n.append(el("b", null, String(k)));
    return n;
  }

  /* Un ranking: de mayor a menor; con exactamente el mismo puntaje, el mismo
   * puesto. Las marcas sin dato van al final, sin puesto; también las que
   * ninguna respuesta nombró en esta dimensión («Sin menciones»), por nombre. */
  const TEXTO_ND = "No disponible: sin menciones en esta dimensión";
  const sinMenciones = (m, col) => !!(m.sin_menciones && m.sin_menciones[col.id]);
  function rankingDe(marcas, col) {
    const tiene = (m) => m[col.id] !== null && m[col.id] !== undefined && !sinMenciones(m, col);
    const con = marcas.filter(tiene).sort((a, b) => b[col.id] - a[col.id] || porNombre(a, b));
    const sin = marcas.filter((m) => !tiene(m)).sort(porNombre);
    let pos = 0, previo = null;
    return con.map((m, k) => {
      if (m[col.id] !== previo) { pos = k + 1; previo = m[col.id]; }
      return { m, v: m[col.id], puesto: pos };
    }).concat(sin.map((m) => ({ m, v: null, puesto: null })));
  }

  function desglose(datos, cid, logoDe, alMarca, alVolver) {
    const c = ((datos && datos.categorias) || []).find((x) => x.category_id === cid);
    if (!c) return null;
    const total = c.marcas.length;
    const rankings = columnas(datos).map((col) => ({ col, filas: rankingDe(c.marcas, col) }));
    const raiz = el("section", "cg cg-desglose");
    raiz.dataset.categoria = c.category_id;
    raiz.dataset.nombre = c.nombre;

    /* «Volver a todos los rubros» en su propia ancla pegajosa: sigue el scroll. */
    const volver = el("button", "cg-ver cg-des-volver");
    volver.type = "button";
    volver.append(el("span", "cg-ver-flecha", "←"), el("span", null, "Volver a todos los rubros"));
    volver.onclick = () => alVolver && alVolver();
    const ancla = el("div", "cg-des-ancla");
    ancla.append(volver);

    const cab = el("header", "cg-des-cab");
    const h = el("h2", "cg-des-titulo");
    h.append(el("span", "cg-des-rubro", "Rubro"), el("span", "cg-des-punto", "•"), c.nombre);
    cab.append(h, el("p", "cg-des-sub", `${total} ${total === 1 ? "marca medida" : "marcas medidas"} en tres rankings, de mejor a peor. ` +
      "Elige una para ver su puesto en cada dimensión y conocer más detalles."));

    /* Buscador de marcas: filtra las pastillas; Enter elige la primera que coincide. */
    const foco = el("div", "cg-foco");
    const fichas = el("div", "cg-foco-marcas");
    fichas.setAttribute("role", "group");
    fichas.setAttribute("aria-label", "Elegir una marca");
    const chips = new Map();
    [...c.marcas].sort(porNombre).forEach((m) => {
      const b = el("button", "cg-foco-chip");
      b.type = "button";
      b.append(el("span", null, m.nombre));
      b.setAttribute("aria-pressed", "false");
      b.onclick = () => elegir(m.brand_id);
      fichas.append(b);
      chips.set(m.brand_id, b);
    });
    const focoCab = el("div", "cg-foco-cab");
    const busca = el("div", "cg-foco-busca");
    const idBuscar = `cg-foco-buscar-${cid}`;
    const lb = el("label", "cg-oculto", "Buscar una marca");
    lb.htmlFor = idBuscar;
    const inp = el("input", "cg-foco-buscar");
    inp.type = "search"; inp.id = idBuscar; inp.placeholder = "Buscar marca"; inp.autocomplete = "off";
    /* En el teléfono el texto del buscador también dice que las marcas se deslizan (reemplaza la línea «O desliza…»). */
    if (window.matchMedia) {
      const mqBusca = window.matchMedia(TELEFONO);
      const ponerPista = () => { inp.placeholder = textoDelBuscador(total, mqBusca.matches); };
      ponerPista();
      if (mqBusca.addEventListener) mqBusca.addEventListener("change", ponerPista);
    }
    const sinCoinc = el("p", "cg-foco-sin", "Ninguna marca coincide con la búsqueda.");
    sinCoinc.hidden = true;
    const visiblesChips = () => [...chips.entries()].filter(([, b]) => !b.hidden);
    inp.addEventListener("input", () => {
      const q = sinTildes(inp.value.trim());
      for (const m of c.marcas) chips.get(m.brand_id).hidden = !!q && !sinTildes(m.nombre).includes(q);
      const vis = visiblesChips();
      sinCoinc.hidden = vis.length > 0;
      foco.classList.toggle("cg-buscando", !!q);
      fichas.scrollLeft = 0;
      revisarFlecha();
      if (q && vis.length === 1) elegir(vis[0][0]);
      /* Sin coincidencias no queda ninguna marca elegida. */
      else if (q && vis.length === 0 && elegidaActual) deselegir();
    });
    inp.addEventListener("keydown", (e) => {
      if (e.key !== "Enter") return;
      const vis = visiblesChips();
      if (vis.length) { e.preventDefault(); elegir(vis[0][0]); }
    });
    busca.append(lb, inp, icono(LUPA, "cg-foco-lupa"));
    focoCab.append(busca);
    /* En el teléfono las marcas van en una sola fila que se desliza; una
     * línea y una flecha avisan que se puede recorrer. En pantallas anchas no
     * se ven. */
    const pistaMarcas = el("p", "cg-foco-pista", `O desliza para elegir entre las ${total} marcas`);
    const flecha = el("button", "cg-foco-flecha", "→");
    flecha.type = "button";
    flecha.setAttribute("aria-label", "Ver más marcas");
    const alFinal = () => fichas.scrollLeft + fichas.clientWidth >= fichas.scrollWidth - 4;
    flecha.onclick = () => fichas.scrollTo({ left: alFinal() ? 0 : fichas.scrollLeft + fichas.clientWidth * 0.7, behavior: sinMovimiento() ? "auto" : "smooth" });
    const carrilMarcas = el("div", "cg-foco-carril");
    carrilMarcas.append(fichas, flecha);
    function revisarFlecha() {
      const fin = alFinal();
      carrilMarcas.classList.toggle("cg-al-final", fin);
      carrilMarcas.classList.toggle("cg-sin-scroll", fichas.scrollWidth <= fichas.clientWidth + 4);
      flecha.setAttribute("aria-label", fin ? "Volver al inicio de las marcas" : "Ver más marcas");
    }
    fichas.addEventListener("scroll", revisarFlecha, { passive: true });
    if (window.ResizeObserver) new ResizeObserver(revisarFlecha).observe(fichas);
    foco.append(focoCab, pistaMarcas, carrilMarcas, sinCoinc);

    /* El resumen de la marca elegida va en un panel flotante, pegado abajo de
     * la pantalla: elegir una marca no mueve la página. */
    const resumen = el("div", "cg-foco-resumen");
    const flota = el("div", "cg-flota");
    flota.setAttribute("aria-live", "polite");
    flota.append(resumen);

    let elegidaActual = null;
    const cols = el("div", "cg-rankings");
    const filasPorMarca = new Map();
    rankings.forEach(({ col, filas }) => {
      const tarjeta = el("section", "cg-rk");
      const tc = el("header", "cg-rk-cab");
      tc.append(el("h3", "cg-rk-titulo", col.nombre));
      /* Las preguntas que se le hacen a la IA para medir esta métrica en este rubro, tal como el servidor las trae. */
      for (const q of ((c.preguntas || {})[col.id] || [])) if (q && q.texto) tc.append(el("p", "cg-rk-pregunta", `“${q.texto}”`));
      tc.append(el("p", "cg-rk-ayuda", col.ayuda));
      const ol = el("ol", "cg-rk-lista");
      filas.forEach((f, k) => {
        const li = el("li");
        const b = el("button", "cg-rk-fila");
        b.type = "button";
        b.dataset.marca = f.m.brand_id;
        const sinM = sinMenciones(f.m, col);
        b.setAttribute("aria-label", sinM
          ? `Sin menciones en ${col.nombre}: ${f.m.nombre}. Seguir esta marca.`
          : `${f.puesto ? f.puesto + "º" : "Sin dato"} en ${col.nombre}: ${f.m.nombre}, ${cifra(f.v, col.signo)}. Seguir esta marca.`);
        b.onclick = () => (elegidaActual === f.m.brand_id ? alMarca(f.m.brand_id) : elegir(f.m.brand_id));
        b.title = f.m.nombre;
        b.onmouseenter = () => sombrear(f.m.brand_id);
        b.onmouseleave = () => sombrear(null);
        /* El número es el puesto (los empatados comparten el suyo), no el lugar en la lista. */
        const pos = f.puesto || k + 1;
        const num = el("span", "cg-rk-num" + (!sinM && pos <= 3 ? ` cg-rk-medalla m${pos}` : ""));
        if (!sinM) num.append(puesto(pos));
        else {
          /* Sin menciones no compite: en vez de un hueco, «ND» (no disponible), atenuado como el número. */
          const nd = el("span", "cg-rk-nd", "ND");
          nd.title = TEXTO_ND;
          nd.setAttribute("role", "img");
          nd.setAttribute("aria-label", TEXTO_ND);
          num.append(nd);
        }
        const lc = el("span", "cg-rk-logo");
        const logo = logoDe(f.m);
        if (logo) lc.append(logo);
        const barra = el("span", "cg-rk-barra" + (col.signo ? " con-signo" : ""));
        const i = el("i");
        if (f.v !== null) {
          if (col.signo) {
            const w = Math.min(Math.abs(f.v), 100) / 2;
            i.style.width = `${w}%`;
            i.style.left = f.v >= 0 ? "50%" : `${50 - w}%`;
            if (f.v < 0) i.classList.add("neg");
          } else i.style.width = `${Math.max(0, Math.min(f.v, 100))}%`;
        }
        barra.append(i);
        if (f.puesto === 1) b.classList.add("primero");
        if (sinM) b.classList.add("sin-menciones");
        b.append(num, lc, el("span", "cg-rk-nombre", f.m.nombre), el("span", "cg-rk-val", sinM ? "Sin menciones" : cifra(f.v, col.signo)), barra);
        /* Para ir directo a la marca: solo se ve en la fila elegida. */
        const ir = el("button", "cg-rk-ir");
        ir.type = "button";
        ir.append("Ver marca", el("span", "cg-ver-flecha", "→"));
        ir.setAttribute("aria-label", `Ver más sobre ${f.m.nombre}`);
        ir.onclick = () => alMarca(f.m.brand_id);
        li.append(b, ir);
        ol.append(li);
        if (!filasPorMarca.has(f.m.brand_id)) filasPorMarca.set(f.m.brand_id, []);
        filasPorMarca.get(f.m.brand_id).push(b);
      });
      tarjeta.append(tc, ol);
      cols.append(tarjeta);
    });

    const nombreDe = (b) => b.querySelector(".cg-rk-nombre").textContent;
    function sombrear(bid) {
      for (const [id, bs] of filasPorMarca) bs.forEach((b) => b.classList.toggle("sombra", id === bid));
    }
    function deselegir() {
      elegidaActual = null;
      for (const [, b] of chips) b.setAttribute("aria-pressed", "false");
      for (const [, bs] of filasPorMarca) bs.forEach((b) => { b.classList.remove("elegida"); b.title = nombreDe(b); });
      resumen.replaceChildren();
      flota.classList.remove("activa");
    }
    function elegir(bid) {
      const m = c.marcas.find((x) => x.brand_id === bid);
      if (!m) return;
      elegidaActual = bid;
      for (const [id, b] of chips) b.setAttribute("aria-pressed", String(id === bid));
      /* En la fila de marcas que se desliza, la elegida queda a la vista. */
      const chip = chips.get(bid);
      if (chip && fichas.scrollWidth > fichas.clientWidth) fichas.scrollTo({ left: chip.offsetLeft - (fichas.clientWidth - chip.offsetWidth) / 2, behavior: sinMovimiento() ? "auto" : "smooth" });
      for (const [id, bs] of filasPorMarca) bs.forEach((b) => {
        b.classList.toggle("elegida", id === bid);
        b.title = id === bid ? `Clic de nuevo para ver ${nombreDe(b)}` : nombreDe(b);
      });
      const quien = el("div", "cg-foco-quien");
      const logo = logoDe(m);
      if (logo) { const lc = el("span", "cg-foco-logo"); lc.append(logo); quien.append(lc); }
      quien.append(el("h3", "cg-foco-nombre", m.nombre));
      const puestos = el("dl", "cg-foco-puestos");
      rankings.forEach(({ col, filas }) => {
        const f = filas.find((x) => x.m.brand_id === bid);
        const d = el("div", "cg-foco-puesto");
        const dd = el("dd");
        const sinM = !!f && sinMenciones(f.m, col);
        const deTexto = (c.de_texto && c.de_texto[col.id]) || `de ${total}`;
        if (sinM) dd.append(el("span", "cg-foco-n cg-foco-sin", "Sin menciones"));
        else dd.append(el("span", "cg-foco-n", f && f.puesto ? `${f.puesto}º` : "—"), el("span", "cg-foco-de", ` ${deTexto}`));
        /* Nombre corto para el resumen compacto del teléfono. */
        const dt = el("dt");
        dt.append(el("span", "cg-dt-largo", col.nombre), el("span", "cg-dt-corto", partible(col.corto || col.nombre)));
        d.append(dt, dd, el("span", "cg-foco-v", sinM ? "" : cifra(f ? f.v : null, col.signo)));
        puestos.append(d);
      });
      const cerrar = el("button", "cg-flota-cerrar", "×");
      cerrar.type = "button";
      cerrar.setAttribute("aria-label", "Quitar la selección");
      cerrar.onclick = () => deselegir();
      const ver = el("button", "cg-ver cg-foco-ver");
      ver.type = "button";
      ver.append(el("span", "cg-ver-txt", "Ver más"), el("span", "cg-ver-flecha", "→"));
      ver.title = `Ver más sobre ${m.nombre}`;
      ver.onclick = () => alMarca(m.brand_id);
      resumen.replaceChildren(quien, puestos, ver, cerrar);
      flota.classList.add("activa");
    }
    /* Escape cierra el panel flotante. */
    raiz.addEventListener("keydown", (e) => { if (e.key === "Escape" && elegidaActual) deselegir(); });

    /* En el teléfono cada ranking es una fila que se desliza y las tres se
     * mueven juntas: la columna N muestra el puesto N de cada uno. Manda la
     * fila que toca la persona. */
    const listas = [...cols.querySelectorAll(".cg-rk-lista")];
    let guia = null;
    listas.forEach((ol) => {
      const tomar = () => { guia = ol; };
      ol.addEventListener("touchstart", tomar, { passive: true });
      ol.addEventListener("pointerdown", tomar);
      ol.addEventListener("wheel", tomar, { passive: true });
      ol.addEventListener("focusin", tomar);
      ol.addEventListener("scroll", () => {
        if (guia && guia !== ol) return;
        for (const otra of listas) if (otra !== ol && otra.scrollLeft !== ol.scrollLeft) otra.scrollLeft = ol.scrollLeft;
      }, { passive: true });
    });

    raiz.append(ancla, cab, foco, cols, flota);
    /* La pista «desliza» se mide contra su padre: va cuando la lista ya está en el documento. */
    requestAnimationFrame(() => listas.forEach(pistaDesliza));
    return raiz;
  }

  /* ── Pista «desliza ›» (teléfono) ──────────────────────────────────────
   * Un degradado del color de la tarjeta cubre el borde derecho de una fila
   * que se desliza, con «desliza ›»: dice que hay más a la derecha. Se va
   * para siempre cuando la persona desliza esa fila. No intercepta toques. */
  /* Las filas de rankings del rubro usan la versión deslizable hasta la tableta
   * (`HASTA_TABLETA`); el resto de los carriles, solo en el teléfono. */
  function pistaDesliza(carril) {
    if (!carril || carril._cgDesliza || !(window.matchMedia && window.matchMedia(cortePista(carril.classList.contains("cg-rk-lista"))).matches)) return;
    const padre = carril.parentElement;
    if (!padre) return;
    carril._cgDesliza = true;
    const b = el("div", "cg-desliza" + (carril.classList.contains("cg-rk-lista") ? " cg-desliza-rk" : ""));
    b.setAttribute("aria-hidden", "true");
    const flecha = el("i");
    const s = svg("svg", { viewBox: "0 0 12 12", width: "12", height: "12" });
    s.append(svg("path", { d: "M4 1.5 8.5 6 4 10.5", fill: "none", stroke: "currentColor", "stroke-width": "2", "stroke-linecap": "round", "stroke-linejoin": "round" }));
    flecha.append(s);
    b.append(flecha, el("span", null, "desliza"));
    padre.classList.add("cg-tiene-desliza");
    padre.append(b);
    let ro = null, io = null;
    const alDeslizar = () => { if (carril.scrollLeft > 6) quitar(); };
    const quitar = () => {
      carril.removeEventListener("scroll", alDeslizar);
      if (ro) ro.disconnect();
      if (io) io.disconnect();
      b.classList.remove("cg-listo");
      setTimeout(() => b.remove(), 400);
    };
    const colocar = () => {
      b.style.top = `${carril.offsetTop}px`;
      b.style.height = `${carril.offsetHeight}px`;
      b.style.right = `${Math.max(0, padre.clientWidth - carril.offsetLeft - carril.offsetWidth)}px`;
      b.hidden = carril.scrollWidth - carril.clientWidth <= 8;
    };
    carril.addEventListener("scroll", alDeslizar, { passive: true });
    if (window.ResizeObserver) { ro = new ResizeObserver(colocar); ro.observe(carril); ro.observe(padre); }
    colocar();
    if (!window.IntersectionObserver) { b.classList.add("cg-listo"); return; }
    io = new IntersectionObserver((es) => {
      if (!es.some((e) => e.isIntersecting)) return;
      io.disconnect(); io = null;
      if (carril.scrollLeft <= 6 && b.isConnected) { colocar(); b.classList.add("cg-listo"); }
    }, { threshold: 0.6 });
    io.observe(carril);
  }

  window.Rubros = { pintar, desglose, laurel, pistaDesliza, cortePista, textoDelBuscador };
})();
