// Filtros de la interfaz y su traduccion a los nombres del backend.
//   padj  -> max_significance_value   (null = sin limite; solo llega desde un filtro guardado)
//   nes   -> min_abs_enrichment_score
//   dir   -> direction
//   q     -> name_query
export const DEFAULT_FILTERS = {
  padj: 0.05,
  nes: 0,
  dir: "all",
  q: "",
  maxRows: 40, // solo afecta al mapa de calor, no se envia
  showNS: false, // solo afecta a la vista, no se envia
  excluded: [], // nombres de tipos celulares desmarcados
};

// Valor "sin restriccion" de cada filtro (ayuda del estado vacio de Panorama)
export const RELAXED = { padj: 0.25, nes: 0, dir: "all", q: "" };

// Lo que busca el buscador global (Ctrl+K): todo, sin limite de significacion
export const SEARCH_FILTERS = {
  max_significance_value: null,
  min_abs_enrichment_score: 0,
  direction: "all",
  name_query: "",
};

export const toApiFilters = (f) => ({
  max_significance_value: f.padj,
  min_abs_enrichment_score: f.nes,
  direction: f.dir,
  name_query: f.q,
});

// AnalysisFilters
export const analysisBody = (collection, cellTypes, f) => ({
  collection,
  cell_types: cellTypes,
  ...toApiFilters(f),
});

// CollectionFilters + pareja
export const pairBody = (collection, a, b, f) => ({
  collection,
  cell_type_a: a,
  cell_type_b: b,
  ...toApiFilters(f),
});

// Filtro guardado -> estado de la interfaz (no toca ni la coleccion ni los tipos)
export const fromPreset = (p) => ({
  padj: p.max_significance_value ?? null,
  nes: p.min_abs_enrichment_score ?? 0,
  dir: p.direction ?? "all",
  q: p.name_query ?? "",
});
export const toPreset = (f) => toApiFilters(f);

export const filtersKey = (f) => JSON.stringify([f.padj, f.nes, f.dir, f.q]);
