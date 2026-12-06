// Catalogo de definiciones de metricas. Se mantiene aqui, en el frontend: el backend
// no tiene endpoint de metricas. Los valores los calcula el backend (jaccard_signed,
// overlap_signed, pct_union, pct_smaller...); aqui solo estan los textos.
export const METRICS = {
  similarity: [
    {
      id: "jaccard_signed",
      label: "Jaccard con signo",
      desc: "concordantes / (nA + nB - concordantes). Concordantes: rutas significativas con el mismo sentido en ambos tipos.",
    },
    {
      id: "overlap_signed",
      label: "Coincidencia sobre el menor",
      desc: "concordantes / min(nA, nB). Cuánto del tipo con menos rutas está incluido en el otro.",
    },
  ],
  geneOverlap: [
    { id: "pct_union", label: "% sobre unión", desc: "genes comunes / genes distintos totales" },
    { id: "pct_smaller", label: "% sobre el menor", desc: "genes comunes / tamaño del core más pequeño" },
  ],
  other: [
    {
      id: "pattern",
      label: "Patrón de ruta",
      desc: "según el signo del NES en los tipos donde la ruta es significativa: mismo sentido (2 o más tipos, todos con el mismo signo), sentido opuesto (exactamente 2 tipos, con signo distinto), mixto (3 o más tipos, con ambos signos) o específica (un solo tipo)",
    },
  ],
};

export const getSimMetric = (id) => METRICS.similarity.find((m) => m.id === id) || METRICS.similarity[0];
