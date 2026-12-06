import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client.js";

export const DEFAULT_PREFS = {
  theme: null, // null: sigue el tema del sistema
  favourites: { pathways: [], genes: [] },
  pin_first_column: true,
  hidden_columns: [], // claves de columna de la tabla, no indices
  last_dataset_id: null,
  tour_seen: false, // el recorrido inicial ya se mostro (antes estaba en localStorage)
  zoom: 1, // zoom de la interfaz (Ctrl/Cmd + y -)
};

// Preferencias guardadas en el backend (GET/PUT /preferences).
// save(patch) acepta un objeto o una funcion (prefs) => patch. Se aplica al momento
// y se envia solo lo que cambia; cada campo se manda entero.
export function usePreferences() {
  const [prefs, setPrefs] = useState(DEFAULT_PREFS);
  const [ready, setReady] = useState(false);
  const ref = useRef(DEFAULT_PREFS);

  useEffect(() => {
    let alive = true;
    api
      .getPreferences()
      .then((p) => {
        if (!alive) return;
        ref.current = { ...DEFAULT_PREFS, ...p, favourites: { ...DEFAULT_PREFS.favourites, ...(p && p.favourites) } };
        setPrefs(ref.current);
      })
      .catch(() => {
        /* se usan los valores por defecto */
      })
      .finally(() => alive && setReady(true));
    return () => {
      alive = false;
    };
  }, []);

  const save = useCallback((patch) => {
    const resolved = typeof patch === "function" ? patch(ref.current) : patch;
    ref.current = { ...ref.current, ...resolved };
    setPrefs(ref.current);
    return api.putPreferences(resolved).catch(() => {
      /* si falla, el cambio queda solo en esta sesion */
    });
  }, []);

  return { prefs, ready, save, ref };
}
