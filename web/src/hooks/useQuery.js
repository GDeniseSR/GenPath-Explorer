import { useCallback, useEffect, useRef, useState } from "react";

// Cache compartida entre todos los usos. Las claves incluyen siempre el dataset y su
// data_version, asi que un cambio de datos nunca reutiliza una respuesta antigua.
const CACHE = new Map();
const MAX_ENTRIES = 60;

function cachePut(key, value) {
  if (CACHE.has(key)) CACHE.delete(key);
  CACHE.set(key, value);
  while (CACHE.size > MAX_ENTRIES) CACHE.delete(CACHE.keys().next().value);
}

// Lanza una peticion cuando cambia `key` y cancela la anterior (AbortController).
//   key      texto que identifica la peticion (null = no pedir nada)
//   fetcher  (signal) => Promise
//   scope    mientras `scope` no cambie, se sigue mostrando el resultado anterior
//            (marcado como `stale`) hasta que llegue el nuevo
export function useQuery(key, fetcher, { enabled = true, scope = "" } = {}) {
  const [state, setState] = useState({ key: null, scope: null, data: null, error: null });
  const [attempt, setAttempt] = useState(0);
  const fetcherRef = useRef(fetcher);
  fetcherRef.current = fetcher;
  const active = enabled && key != null;

  useEffect(() => {
    if (!active) return undefined;
    if (CACHE.has(key)) {
      setState({ key, scope, data: CACHE.get(key), error: null });
      return undefined;
    }
    const ctrl = new AbortController();
    fetcherRef.current(ctrl.signal).then(
      (data) => {
        if (ctrl.signal.aborted) return;
        cachePut(key, data);
        setState({ key, scope, data, error: null });
      },
      (error) => {
        if (ctrl.signal.aborted || (error && error.name === "AbortError")) return;
        setState({ key, scope, data: null, error });
      }
    );
    return () => ctrl.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, active, attempt]);

  const current = active && state.key === key;
  let data = null;
  let error = null;
  if (current) {
    data = state.data;
    error = state.error;
  } else if (active && state.scope === scope && state.data) {
    data = state.data;
  }
  const loading = active && !current;

  const retry = useCallback(() => {
    CACHE.delete(key);
    setAttempt((a) => a + 1);
  }, [key]);

  return { data, error, loading, stale: loading && data != null, retry };
}

// Devuelve `value` con retraso: sirve para no pedir al servidor en cada paso de un deslizador.
export function useDebounced(value, delay = 350) {
  const key = JSON.stringify(value);
  const [state, setState] = useState({ key, value });
  useEffect(() => {
    if (state.key === key) return undefined;
    const t = setTimeout(() => setState({ key, value }), delay);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, delay]);
  return state.value;
}
