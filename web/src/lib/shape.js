// Adapta las respuestas del backend a lo que necesitan las vistas.
// Aqui NO se calcula nada del analisis: solo se indexa y se ordena para mostrar.
import { clip, pretty } from "./format.js";

// Colecciones y tipos celulares disponibles. Sale de GET /dataset/{id} (files):
// solo cuentan los archivos actuales (is_current). Los tipos cuyos archivos tienen
// todos errores no aparecen aqui: solo se ven, en gris, en la pestana Datos.
export function buildModel(files, coll) {
  const current = files.filter((f) => f.is_current && f.collection);
  const colls = [];
  current.forEach((f) => {
    if (!colls.includes(f.collection)) colls.push(f.collection);
  });
  const cur = colls.includes(coll) ? coll : colls[0] || "";
  const cts = current
    .filter((f) => f.collection === cur)
    .map((f) => ({ name: f.cell_type, short: clip(f.cell_type, 12), file: f }));
  return { colls, coll: cur, cts, names: cts.map((c) => c.name) };
}

// Respuesta de POST /analysis -> estructuras con indices para las vistas.
export function shapeAnalysis(raw) {
  const cts = raw.cell_types.map((c) => ({
    name: c.cell_type,
    short: clip(c.cell_type, 12),
    fileId: c.file_id,
    filename: c.filename,
    source: c.significance_source,
    significantCount: c.significant_count,
    rows: c.rows,
    byId: new Map(c.rows.map((r) => [r.pathway_id, r])),
  }));
  const ctByName = new Map(cts.map((c) => [c.name, c]));
  const patById = new Map(raw.patterns.map((p) => [p.pathway_id, p]));

  const ids = new Set();
  cts.forEach((c) => c.rows.forEach((r) => ids.add(r.pathway_id)));
  const pathwayIds = [...ids].sort((a, b) => pretty(a).localeCompare(pretty(b)));

  // Parejas orientadas: sim.get(a, b) devuelve la pareja con A y B en ese orden.
  const sims = new Map();
  raw.similarities.forEach((s) => {
    sims.set(s.cell_type_a + "\u0000" + s.cell_type_b, s);
    sims.set(s.cell_type_b + "\u0000" + s.cell_type_a, {
      ...s,
      cell_type_a: s.cell_type_b,
      cell_type_b: s.cell_type_a,
      significant_a: s.significant_b,
      significant_b: s.significant_a,
    });
  });

  // Columnas de significacion distintas entre los tipos de este analisis
  const bySource = new Map();
  cts.forEach((c) => {
    if (!bySource.has(c.source)) bySource.set(c.source, []);
    bySource.get(c.source).push(c.name);
  });

  return {
    raw,
    version: raw.data_version,
    cts,
    ctByName,
    patterns: raw.patterns,
    patById,
    similarities: raw.similarities,
    sim: (a, b) => sims.get(a + "\u0000" + b) || null,
    pathwayIds,
    bySource,
    mixedSources: bySource.size > 1,
  };
}

// Pareja de tipos a comparar: la elegida si sigue disponible; si no, los dos primeros.
export function resolvePair(names, a, b) {
  if (!names.length) return { a: null, b: null };
  const ra = names.includes(a) ? a : names[0];
  let rb = names.includes(b) && b !== ra ? b : null;
  if (rb == null) rb = names.find((n) => n !== ra) ?? null;
  return { a: ra, b: rb };
}

// Fila de una ruta en un tipo (o null)
export const rowOf = (an, ct, id) => (an && an.ctByName.get(ct) ? an.ctByName.get(ct).byId.get(id) || null : null);
