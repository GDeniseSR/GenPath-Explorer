import { DEFAULT_FILTERS } from "./filters.js";

export const TABS = ["panorama", "comparar", "ruta", "genes", "tabla", "datos", "interp", "guia"];

// Estado de la vista -> texto para la URL (sirve para "Copiar enlace")
export function encodeHash(view, filters, coll, datasetId) {
  const D = DEFAULT_FILTERS;
  const p = ["tab=" + view.tab];
  if (datasetId) p.push("ds=" + datasetId);
  if (filters.padj !== D.padj) p.push("padj=" + (filters.padj === null ? "none" : filters.padj));
  if (filters.nes) p.push("nes=" + filters.nes);
  if (filters.dir !== "all") p.push("dir=" + filters.dir);
  if (filters.q) p.push("q=" + encodeURIComponent(filters.q));
  if (filters.excluded.length) p.push("ex=" + encodeURIComponent(filters.excluded.join("|")));
  if (coll) p.push("coll=" + encodeURIComponent(coll));
  if (view.pw) p.push("pw=" + encodeURIComponent(view.pw));
  if (view.a) p.push("a=" + encodeURIComponent(view.a));
  if (view.b) p.push("b=" + encodeURIComponent(view.b));
  if (view.gene) {
    p.push("gene=" + encodeURIComponent(view.gene));
    if (view.geneAll) p.push("gall=1");
  }
  return p.join("&");
}

// Texto de la URL -> estado inicial
export function decodeHash(hash) {
  const h = (hash || "").replace(/^#/, "");
  const out = { found: false, view: {}, filters: {}, coll: "", ds: null, hasEx: false };
  if (!h.includes("=")) return out;
  const o = {};
  h.split("&").forEach((kv) => {
    const i = kv.indexOf("=");
    if (i > 0) {
      try {
        o[kv.slice(0, i)] = decodeURIComponent(kv.slice(i + 1));
      } catch (e) {
        /* parametro mal formado */
      }
    }
  });
  out.found = true;
  if (o.tab && TABS.includes(o.tab)) out.view.tab = o.tab;
  if (o.pw) out.view.pw = o.pw;
  if (o.a) out.view.a = o.a;
  if (o.b) out.view.b = o.b;
  if (o.gene) {
    out.view.gene = o.gene;
    out.view.geneAll = o.gall === "1";
  }
  if (o.padj === "none") out.filters.padj = null;
  else if (o.padj && !isNaN(+o.padj)) out.filters.padj = +o.padj;
  if (o.nes && !isNaN(+o.nes)) out.filters.nes = +o.nes;
  if (o.dir && ["all", "up", "down"].includes(o.dir)) out.filters.dir = o.dir;
  if (o.q) out.filters.q = o.q;
  if (o.ex != null) {
    out.filters.excluded = o.ex ? o.ex.split("|") : [];
    out.hasEx = true;
  }
  if (o.coll) out.coll = o.coll;
  if (o.ds && !isNaN(+o.ds)) out.ds = +o.ds;
  return out;
}
