// Nombres legibles de las rutas. Los calcula el backend (POST /api/pathways/pretty):
// se le manda una lista de pathway_id y devuelve { id: nombre }.
// pretty(id) es sincrona: devuelve el nombre si ya se conoce; si no, devuelve el id, lo pide
// al servidor (todos los que falten juntos, en una sola peticion) y avisa a la interfaz.
import { api } from "../api/client.js";
import { reportError } from "./logger.js";

const names = new Map();
const pending = new Set(); // por pedir (se juntan en una sola peticion)
const requested = new Set(); // ya pedidos y sin respuesta todavia
const failed = new Set(); // no se reintentan en bucle si el servidor no responde
const listeners = new Set();
let version = 0;
let timer = null;
let chain = Promise.resolve(); // las peticiones van una detras de otra

const notify = () => {
  version += 1;
  listeners.forEach((l) => l());
};

async function flush(ids) {
  try {
    const res = await api.prettyPathways(ids);
    Object.entries(res.names || {}).forEach(([id, name]) => names.set(id, name));
    ids.forEach((id) => {
      if (!names.has(id)) failed.add(id);
    });
  } catch (e) {
    ids.forEach((id) => failed.add(id));
    reportError(e instanceof Error ? e : String(e), { level: "warning" });
  }
  ids.forEach((id) => requested.delete(id));
  notify();
}

function request(ids) {
  ids.forEach((id) => {
    if (!names.has(id) && !failed.has(id) && !requested.has(id)) pending.add(id);
  });
  if (pending.size && timer === null) {
    timer = setTimeout(() => {
      timer = null;
      const batch = [...pending];
      pending.clear();
      batch.forEach((id) => requested.add(id));
      chain = chain.then(() => flush(batch));
    }, 0);
  }
}

// HALLMARK_INTERFERON_ALPHA_RESPONSE -> "Interferon alpha response"
export function pretty(id) {
  const key = String(id);
  const name = names.get(key);
  if (name !== undefined) return name;
  request([key]);
  return key;
}

// Espera a tener los nombres de estas rutas (para no mostrar los ids un instante).
// Nunca falla: si el servidor no responde, se sigue con los ids.
export function ensurePretty(ids) {
  request(ids);
  // El temporizador de request() se dispara antes que este (mismo retraso, en orden).
  return new Promise((resolve) => setTimeout(() => chain.then(resolve, resolve), 0));
}

export const subscribePretty = (listener) => {
  listeners.add(listener);
  return () => listeners.delete(listener);
};
export const prettyVersion = () => version;
