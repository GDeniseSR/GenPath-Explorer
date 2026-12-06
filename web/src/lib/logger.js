// Errores de la pagina -> POST /api/log (el backend los escribe en su mismo archivo de logs).
// Nunca debe fallar ni generar errores nuevos: si el servidor no responde, se descarta.
const URL = "/api/log";
const MAX_PER_SESSION = 100;
const MAX_MESSAGE = 2000;
const MAX_STACK = 8000;
const MAX_SOURCE = 500;
const MAX_PAGE = 500;

let sent = 0;
const seen = new Set();

const cut = (text, n) => (text == null ? undefined : String(text).slice(0, n));
const route = () => cut(window.location.hash.replace(/^#/, "") || window.location.pathname, MAX_PAGE);

function send(entry) {
  try {
    if (sent >= MAX_PER_SESSION) return;
    // El mismo error repetido en bucle se envia una sola vez
    const key = [entry.level, entry.message, entry.source, entry.line, entry.column].join("|");
    if (seen.has(key)) return;
    seen.add(key);
    sent += 1;
    fetch(URL, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(entry),
      keepalive: true,
    }).catch(() => {});
  } catch (e) {
    /* el registro de errores no puede dar errores */
  }
}

// Envia un error (Error, texto o cualquier valor lanzado). extra: { source, line, column, level }
export function reportError(error, extra = {}) {
  try {
    const isError = error instanceof Error;
    send({
      level: extra.level || "error",
      message: cut(isError ? `${error.name}: ${error.message}` : String(error), MAX_MESSAGE) || "Error sin mensaje",
      source: cut(extra.source, MAX_SOURCE),
      line: Number.isFinite(extra.line) ? extra.line : undefined,
      column: Number.isFinite(extra.column) ? extra.column : undefined,
      stack: isError ? cut(error.stack, MAX_STACK) : undefined,
      page: route(),
    });
  } catch (e) {
    /* nada */
  }
}

// Errores que nadie captura: window.onerror y promesas rechazadas sin catch.
export function installErrorReporting() {
  window.addEventListener("error", (event) => {
    // Los fallos de carga de recursos (img, script) no traen "error" ni mensaje util
    if (!event.error && !event.message) return;
    reportError(event.error || event.message, { source: event.filename, line: event.lineno, column: event.colno });
  });
  window.addEventListener("unhandledrejection", (event) => {
    const r = event.reason;
    // Una peticion cancelada a proposito no es un error
    if (r && r.name === "AbortError") return;
    reportError(r instanceof Error ? r : `Promesa rechazada sin capturar: ${String(r)}`);
  });
}
