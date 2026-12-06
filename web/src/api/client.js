// Cliente de la API. Todas las llamadas al backend pasan por aqui.
// Documentacion de la API: http://127.0.0.1:28473/docs
import { describeError } from "../lib/messages.js";

const BASE = "/api";

export class ApiError extends Error {
  constructor(message, status, detail) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }
}

async function request(path, options) {
  let res;
  try {
    res = await fetch(BASE + path, options);
  } catch (e) {
    if (e && e.name === "AbortError") throw e;
    throw new ApiError(describeError(0), 0, null);
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const body = await res.json();
      if (body && body.detail !== undefined) detail = body.detail;
    } catch (e) {
      /* sin cuerpo JSON */
    }
    throw new ApiError(describeError(res.status, detail, path), res.status, detail);
  }
  return res.json();
}

const json = (method, body, extra) => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
  ...extra,
});
const post = (path, body, opts = {}) => request(path, json("POST", body, { signal: opts.signal }));
const enc = encodeURIComponent;

// Query string de GET /dataset/{id}. null o vacio = no se envia (sin limite / sin filtro).
function datasetQuery(f) {
  if (!f) return "";
  const q = new URLSearchParams();
  if (f.collection) q.set("collection", f.collection);
  if (f.max_significance_value != null) q.set("max_significance_value", String(f.max_significance_value));
  if (f.min_abs_enrichment_score != null) q.set("min_abs_enrichment_score", String(f.min_abs_enrichment_score));
  if (f.direction && f.direction !== "all") q.set("direction", f.direction);
  if (f.name_query) q.set("name_query", f.name_query);
  const s = q.toString();
  return s ? "?" + s : "";
}

// ---------------------------------------------------------------------------
// Interpretacion: POST /explanation/{id} responde con server-sent events.
// Eventos: progress | fallback (los que haya, en orden) y uno final: result | failure | cancelled.
// ---------------------------------------------------------------------------

// Convierte los trozos de texto del stream en eventos { event, data }.
// Un evento termina con una linea en blanco; las lineas que empiezan por ":" son comentarios.
function createSseParser(onEvent) {
  let buffer = "";
  let event = "message";
  let data = [];
  const flush = () => {
    if (data.length) {
      const raw = data.join("\n");
      let parsed = raw;
      try {
        parsed = JSON.parse(raw);
      } catch (e) {
        /* se deja el texto tal cual */
      }
      onEvent({ event, data: parsed });
    }
    event = "message";
    data = [];
  };
  const line = (l) => {
    if (l === "") return flush();
    if (l.startsWith(":")) return;
    const i = l.indexOf(":");
    const field = i < 0 ? l : l.slice(0, i);
    let value = i < 0 ? "" : l.slice(i + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") event = value;
    else if (field === "data") data.push(value);
  };
  return {
    push(chunk) {
      buffer += chunk;
      const lines = buffer.split(/\r\n|\n|\r/);
      buffer = lines.pop(); // la ultima puede estar a medias
      lines.forEach(line);
    },
    end() {
      if (buffer) line(buffer);
      buffer = "";
      flush();
    },
  };
}

// Lanza la generacion y llama a onEvent({ event, data }) por cada evento segun llega.
// Resuelve con el evento final ({ event: "result" | "failure" | "cancelled", data }).
// Los errores previos al stream (clave que falta, dataset que no existe...) son un ApiError normal.
async function streamExplanation(datasetId, body, { refresh, signal, onEvent } = {}) {
  const path = `/explanation/${datasetId}?refresh=${refresh ? "true" : "false"}`;
  let res;
  try {
    res = await fetch(BASE + path, json("POST", body, { signal, headers: { "Content-Type": "application/json", Accept: "text/event-stream" } }));
  } catch (e) {
    if (e && e.name === "AbortError") throw e;
    throw new ApiError(describeError(0), 0, null);
  }
  if (!res.ok) {
    let detail = res.statusText;
    try {
      const b = await res.json();
      if (b && b.detail !== undefined) detail = b.detail;
    } catch (e) {
      /* sin cuerpo JSON */
    }
    throw new ApiError(describeError(res.status, detail, path), res.status, detail);
  }
  if (!res.body) throw new ApiError("El navegador no admite la lectura del stream de eventos.", 0, null);

  let final = null;
  const parser = createSseParser((ev) => {
    if (ev.event === "result" || ev.event === "failure" || ev.event === "cancelled") final = ev;
    if (onEvent) onEvent(ev);
  });
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      parser.push(decoder.decode(value, { stream: true }));
    }
    parser.push(decoder.decode());
    parser.end();
  } catch (e) {
    if (e && e.name === "AbortError") throw e;
    if (!final) throw new ApiError("Se perdió la conexión con el servidor mientras se generaba la interpretación.", 0, null);
  }
  if (!final) throw new ApiError("La generación terminó sin devolver ningún resultado.", 0, null);
  return final;
}

export const api = {
  // ---------------- datasets y archivos
  getDatasets: () => request("/datasets"),
  // filters (opcional): { collection, max_significance_value, min_abs_enrichment_score, direction, name_query }
  getDataset: (id, filters, opts = {}) => request(`/dataset/${id}${datasetQuery(filters)}`, { signal: opts.signal }),

  updateDataset: (id, patch) => request(`/dataset/${id}`, json("PUT", patch)),
  deleteDataset: (id) => request(`/dataset/${id}`, { method: "DELETE" }),
  deleteAllDatasets: () => request("/datasets", { method: "DELETE" }),
  // Borra TODO lo que hay en la base de datos: datasets, archivos, interpretaciones guardadas,
  // preferencias y filtros guardados. No toca las claves de API (estan en el almacen del sistema).
  deleteAllData: () => request("/database", { method: "DELETE" }),

  // Crea un dataset nuevo con los archivos subidos.
  importFiles: (name, description, files) => {
    const form = new FormData();
    form.append("dataset_name", name || "");
    form.append("dataset_description", description || "");
    files.forEach((f) => form.append("files", f, f.name));
    return request("/import", { method: "POST", body: form });
  },
  // Anade archivos a un dataset existente.
  addFiles: (datasetId, files) => {
    const form = new FormData();
    files.forEach((f) => form.append("files", f, f.name));
    return request(`/dataset/${datasetId}/files`, { method: "POST", body: form });
  },

  // patch: { cell_type?, collection?, column_mapping?, significance_source? }
  // significance_source: "padj" | "qvalue" | "pvalue" | "auto"
  updateFile: (fileId, patch) => request(`/file/${fileId}`, json("PUT", patch)),
  deleteFile: (fileId) => request(`/file/${fileId}`, { method: "DELETE" }),

  templateUrl: `${BASE}/template`,

  // ---------------- analisis (todo POST, filtros en el cuerpo)
  // body de analysis: { collection, cell_types, max_significance_value, min_abs_enrichment_score, direction, name_query }
  analysis: (datasetId, body, opts) => post(`/dataset/${datasetId}/analysis`, body, opts),
  // body: { collection, cell_type_a, cell_type_b, ...filtros }
  analysisPair: (datasetId, body, opts) => post(`/dataset/${datasetId}/analysis/pair`, body, opts),
  // body: analysis + { pathway_id }
  analysisPathway: (datasetId, body, opts) => post(`/dataset/${datasetId}/analysis/pathway`, body, opts),
  // body: analysis + { min_cell_types }
  analysisGenes: (datasetId, body, opts) => post(`/dataset/${datasetId}/analysis/genes`, body, opts),
  // Nombres legibles de las rutas: { pathway_ids: [...] } -> { names: { id: nombre } }
  prettyPathways: (pathwayIds, opts) => post("/pathways/pretty", { pathway_ids: pathwayIds }, opts),
  // body: analysis + { gene }
  analysisGeneAppearances: (datasetId, body, opts) => post(`/dataset/${datasetId}/analysis/gene-appearances`, body, opts),

  // ---------------- preferencias y filtros guardados
  getPreferences: () => request("/preferences"),
  // Solo se guardan los campos enviados; cada campo se sustituye entero.
  putPreferences: (patch) => request("/preferences", json("PUT", patch)),

  // -> { presets: { [nombre]: { max_significance_value, min_abs_enrichment_score, direction, name_query } } }
  getFilterPresets: () => request("/filter-presets"),
  putFilterPreset: (name, filters) => request(`/filter-presets/${enc(name)}`, json("PUT", filters)),
  deleteFilterPreset: (name) => request(`/filter-presets/${enc(name)}`, { method: "DELETE" }),

  // ---------------- interpretacion
  // Generar devuelve un stream de eventos (SSE), no un JSON. Ver streamExplanation.
  // Devuelve { explanation: ExplanationResponse | null }; nunca llama a un modelo.
  getCachedExplanation: (datasetId, body, opts = {}) => post(`/explanation/${datasetId}/cached`, body, opts),
  streamExplanation,
  cancelExplanation: (datasetId) => request(`/explanation/${datasetId}/cancel`, { method: "POST" }),

  getExplanationSettings: () => request("/explanation/settings"),
  putExplanationSettings: (settings) => request("/explanation/settings", json("PUT", settings)),
  getProviders: () => request("/explanation/providers"),
  getModels: (provider, { refresh } = {}) => request(`/explanation/providers/${enc(provider)}/models${refresh ? "?refresh=true" : ""}`),
  getApiKeyStates: () => request("/explanation/providers/api-key"), // [{ provider, has_api_key }]
  putApiKey: (provider, apiKey) => request(`/explanation/providers/${enc(provider)}/api-key`, json("PUT", { api_key: apiKey })),
  deleteApiKey: (provider) => request(`/explanation/providers/${enc(provider)}/api-key`, { method: "DELETE" }),
};
