import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client.js";

// Ajustes de la interpretacion (modelo generador, juez...). El backend los devuelve
// con valores por defecto aunque no haya nada guardado ni clave de API.
export function useExplanationSettings() {
  const [state, setState] = useState({ settings: null, error: null, loading: true });

  const reload = useCallback(async () => {
    try {
      const settings = await api.getExplanationSettings();
      setState({ settings, error: null, loading: false });
    } catch (error) {
      setState((s) => ({ ...s, error, loading: false }));
    }
  }, []);

  useEffect(() => {
    reload();
  }, [reload]);

  const set = useCallback((settings) => setState({ settings, error: null, loading: false }), []);

  return { ...state, reload, set };
}
