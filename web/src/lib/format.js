export const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
export const fmt = (x, d) => (x == null ? "-" : (x >= 0 ? "" : "-") + Math.abs(x).toFixed(d));
export const fmtS = (x, d) => (x == null ? "-" : (x >= 0 ? "+" : "-") + Math.abs(x).toFixed(d));
// p, q y significacion pueden ser null (por ejemplo, padj cuando el archivo solo tiene p valor)
export const fmtP = (p) => (p == null ? "-" : p < 0.001 ? p.toExponential(1) : p.toFixed(4));
export const stars = (p) => (p == null ? "" : p < 0.001 ? "***" : p < 0.01 ? "**" : p < 0.05 ? "*" : "");
// Porcentajes del backend: ya van de 0 a 100 y pueden ser null
export const pct = (x) => (x == null ? "-" : Math.round(x) + " %");
// Numero opcional (tamano de la ruta, etc.)
export const num = (x) => (x == null ? "-" : x);
export const clip = (s, n) => (s.length > n ? s.slice(0, n - 1) + "." : s);
export const fmtPadj = (v) => (+v).toFixed(4).replace(/0+$/, "").replace(/\.$/, ".0");

// Los nombres legibles de las rutas vienen del backend (ver prettyNames.js)
export { pretty } from "./prettyNames.js";

// Colores de datos (enriquecida = ladrillo, suprimida = azul de tinta)
export const UPC = "#a23b2f";
export const DNC = "#2d5b8c";

// Escala divergente del mapa de calor (NES -2.6 azul, +2.6 ladrillo)
export function colorFor(v, dark) {
  const t = clamp(v / 2.6, -1, 1);
  const from = t < 0 ? [45, 91, 140] : [162, 59, 47];
  const white = dark ? [32, 37, 45] : [248, 248, 246];
  const k = Math.abs(t);
  return "rgb(" + [0, 1, 2].map((i) => Math.round(white[i] + (from[i] - white[i]) * k)).join(",") + ")";
}
export const txtColor = (v, dark) => (dark ? "#f1f3f5" : Math.abs(v) > 1.5 ? "#fff" : "#1f2329");
export function teal(v, dark) {
  const white = dark ? [32, 37, 45] : [248, 248, 246];
  const to = [31, 67, 120];
  return "rgb(" + [0, 1, 2].map((i) => Math.round(white[i] + (to[i] - white[i]) * clamp(v, 0, 1))).join(",") + ")";
}

// Patrones del backend: same | opposite | mixed | specific
export const typeLabel = (t) =>
  t === "same" ? "mismo sentido" : t === "opposite" ? "sentido opuesto" : t === "mixed" ? "mixto" : t === "specific" ? "específica" : "no significativa";
export const dirWord = (nes) => (nes > 0 ? "enriquecida" : "suprimida");

export function saveBlob(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}
export const saveText = (txt, type, name) => saveBlob(new Blob([txt], { type }), name);
