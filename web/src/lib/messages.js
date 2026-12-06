// El backend devuelve avisos y errores de archivo como { code, params }, y los errores
// HTTP como { detail }. Aqui se traducen a texto para el usuario.
const COLUMN_NAMES = { pathway_id: "ruta", nes: "NES", significance: "significación (p ajustado, q valor o p valor)" };

export function translateMessage(msg) {
  if (!msg) return "";
  const p = msg.params || {};
  switch (msg.code) {
    case "empty_file":
      return "El archivo solo tiene cabecera, sin filas. Puede ser “ninguna ruta significativa” o un archivo mal exportado.";
    case "missing_columns":
      return (
        "Faltan columnas obligatorias: " +
        (p.columns || []).map((c) => COLUMN_NAMES[c] || c).join(", ") +
        ". Elige la columna correcta en “Columnas”."
      );
    case "no_valid_rows":
      return "Ninguna fila válida (revisa las columnas de ruta, NES y significación).";
    case "pvalue_not_adjusted":
      // has_adjusted: el archivo tiene una columna ajustada que no se usa (se eligió el p valor a propósito)
      return p.has_adjusted
        ? `Se usa el p valor (“${p.column}”) aunque el archivo tiene una columna ajustada. El p valor no está corregido por tests múltiples.`
        : `El archivo no tiene columna de p ajustado ni de q valor: se usa el p valor (“${p.column}”) tal cual. No está corregido por tests múltiples.`;
    case "rows_skipped":
      return `${p.count} filas ignoradas por falta de ruta, NES o significación.`;
    case "duplicate_pathways":
      return `${p.count} rutas repetidas en el archivo; se usa la última.`;
    case "no_genes":
      return "Sin genes core: no habrá análisis de genes comunes para este archivo.";
    case "read_error":
      return "No se pudo leer el archivo: " + (p.reason || "formato no válido") + ".";
    default:
      return msg.code + (Object.keys(p).length ? " " + JSON.stringify(p) : "");
  }
}

export const FIELD_LABELS = {
  pathway_id: "Ruta (ID)",
  nes: "NES",
  padj: "p ajustado",
  pvalue: "p valor",
  qvalue: "q valor",
  size: "Tamaño",
  genes: "Genes core",
  es: "ES",
  rank: "Rank",
};
export const FIELD_ORDER = ["pathway_id", "nes", "padj", "pvalue", "qvalue", "size", "genes", "es", "rank"];

export const SIGNIFICANCE_LABELS = { padj: "p ajustado", qvalue: "q valor", pvalue: "p valor" };

// Detectores del verificador de la interpretacion
export const CHECK_LABELS = {
  unknown_gene: "Gen desconocido",
  unknown_pathway: "Ruta desconocida",
  unknown_cell_type: "Tipo celular desconocido",
  unknown_number: "Cifra desconocida",
  omission: "Omisión",
  groundedness: "Respaldo en los datos",
  consistency: "Coherencia",
  completeness: "Completitud",
};
export const JUDGE_CHECKS = ["groundedness", "consistency", "completeness"];
export const SEVERITY_LABELS = { critical: "Crítico", serious: "Grave", minor: "Menor" };

// Pasos de la generacion y secciones del texto (eventos progress y fallback)
export const STEP_LABELS = { generating: "Redactando", judging: "Revisando con el juez", correcting: "Corrigiendo" };
export const SECTION_LABELS = { summary: "Resumen", similarities: "Similitudes", differences: "Diferencias", common_genes: "Genes comunes" };
export const SECTION_ORDER = ["summary", "similarities", "differences", "common_genes"];
// Errores de proveedor (failure y fallback.reason)
export const PROVIDER_ERROR_LABELS = {
  rate_limit: "Proveedor o modelo no disponible",
  too_large: "Petición demasiado grande para el modelo",
  unavailable: "Proveedor no disponible",
  invalid_output: "Respuesta con formato no válido",
  auth: "Clave de API rechazada",
  bad_request: "Modelo o petición rechazados",
};
export const ROLE_LABELS = { generator: "generador", judge: "juez" };

export const PROVIDER_LABELS = { gemini: "Google Gemini", groq: "Groq" };
export const providerLabel = (p) => PROVIDER_LABELS[p] || p;

// ---------------------------------------------------------------------------
// Errores HTTP -> texto en castellano
// ---------------------------------------------------------------------------
const FIELD_NAMES = {
  max_significance_value: "Significación máxima",
  min_abs_enrichment_score: "|NES| mínimo",
  direction: "Sentido",
  name_query: "Filtro por nombre",
  collection: "Colección",
  cell_types: "Tipos celulares",
  cell_type_a: "Tipo A",
  cell_type_b: "Tipo B",
  pathway_id: "Ruta",
  gene: "Gen",
  min_cell_types: "Mínimo de tipos",
  api_key: "Clave de API",
  provider: "Proveedor",
  model_id: "Modelo",
  generator: "Modelo generador",
  judge: "Modelo juez",
  use_judge: "Uso del juez",
  max_corrections: "Correcciones máximas",
  use_fallback: "Modelo de respaldo",
  theme: "Tema",
  hidden_columns: "Columnas ocultas",
  dataset_name: "Nombre del dataset",
  cell_type: "Tipo celular",
  significance_source: "Columna de significación",
};

function validationMessage(list) {
  const parts = list.map((d) => {
    const loc = Array.isArray(d.loc) ? d.loc.filter((x) => x !== "body" && x !== "query" && x !== "path") : [];
    const key = loc.length ? loc[loc.length - 1] : "";
    const name = FIELD_NAMES[key] || (key ? String(key) : "Valor");
    const ctx = d.ctx || {};
    const msg = String(d.msg || "");
    switch (d.type) {
      case "greater_than_equal":
      case "less_than_equal":
      case "greater_than":
      case "less_than":
        return `${name} fuera de rango.`;
      case "too_short":
        return key === "cell_types"
          ? `Elige al menos ${ctx.min_length ?? 1} ${ctx.min_length === 1 ? "tipo celular" : "tipos celulares"}.`
          : `${name}: demasiado corto.`;
      case "string_too_short":
        return `${name} no puede estar vacío.`;
      case "string_too_long":
        return `${name} es demasiado largo.`;
      case "missing":
        return `Falta ${name.toLowerCase()}.`;
      case "literal_error":
      case "enum":
        return `${name}: valor no admitido.`;
      case "value_error":
        if (/different/i.test(msg)) return "Elige dos tipos celulares distintos.";
        if (/repeated/i.test(msg)) return "Los tipos celulares no pueden repetirse.";
        if (/judge/i.test(msg)) return "Elige un modelo juez o desactiva el juez.";
        return `${name}: valor no válido.`;
      default:
        return `${name}: valor no válido.`;
    }
  });
  return [...new Set(parts)].join(" ");
}

export function describeError(status, detail, path = "") {
  const text = typeof detail === "string" ? detail : "";
  if (status === 0) return "No se pudo conectar con el servidor.";
  if (status === 422) {
    if (Array.isArray(detail)) return validationMessage(detail);
    if (path.includes("/explanation/settings"))
      return "El modelo elegido no está disponible para ese proveedor. Actualiza la lista de modelos y elige otro.";
    if (path.includes("/analysis") || path.startsWith("/explanation/"))
      return "Alguno de los tipos celulares elegidos ya no tiene un archivo actual en esta colección. Vuelve a elegir los tipos.";
    if (path.startsWith("/filter-presets")) return "El nombre del filtro guardado no es válido.";
    if (path.startsWith("/file/")) {
      if (/no column mapped/i.test(text)) return "El archivo no tiene ninguna columna asignada a esa significación.";
      if (/unknown/i.test(text)) return "Se indicó un campo o una columna que no existe en el archivo.";
    }
    return "Los datos enviados no son válidos.";
  }
  if (status === 404) {
    if (path.includes("/analysis/pathway")) return "La ruta no está en ninguno de los tipos celulares seleccionados.";
    if (path.includes("/analysis/gene-appearances")) return "El gen no aparece en el core_enrichment de los tipos celulares seleccionados.";
    if (path.startsWith("/filter-presets")) return "Ese filtro guardado ya no existe.";
    if (path.startsWith("/file/")) return "El archivo ya no existe.";
    if (path.startsWith("/dataset/") || path.startsWith("/explanation/")) return "El dataset ya no existe.";
    return "No se encontró lo que se pedía.";
  }
  if (status === 400) {
    if (path.includes("api-key")) return "La clave de API está vacía o el proveedor la ha rechazado.";
    return "Falta la clave de API de este proveedor o ha sido rechazada.";
  }
  if (status === 500) {
    if (/keyring/i.test(text)) return "Este sistema no tiene un almacén seguro de claves (keyring) disponible.";
    return "Error interno del servidor.";
  }
  if (status === 502) return "No se pudo contactar con el proveedor del modelo, o su respuesta no fue válida.";
  return text || "Error inesperado del servidor.";
}
