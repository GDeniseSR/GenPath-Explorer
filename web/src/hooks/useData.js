import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client.js";

const EMPTY = { dataset: null, files: [] };

// Carga la lista de datasets, el dataset activo y sus archivos (con is_current).
// Las filas de cada ruta ya no se descargan: el analisis lo hace el backend.
// prefsH: resultado de usePreferences (se usa last_dataset_id).
export function useData(preferredId, prefsH) {
  const [datasets, setDatasets] = useState(null); // null = cargando
  const [activeId, setActiveId] = useState(null);
  const [detail, setDetail] = useState(EMPTY);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const req = useRef(0);
  const listRef = useRef([]);
  const prefsRef = useRef(prefsH);
  prefsRef.current = prefsH;

  const loadDataset = useCallback(async (id) => {
    const my = ++req.current;
    setLoading(true);
    try {
      const res = await api.getDataset(id);
      if (my !== req.current) return null; // llego una peticion mas nueva
      setDetail({ dataset: res.dataset, files: res.files });
      setError(null);
      return res;
    } catch (e) {
      if (my === req.current) setError(e);
      throw e;
    } finally {
      if (my === req.current) setLoading(false);
    }
  }, []);

  const refreshList = useCallback(async () => {
    const res = await api.getDatasets();
    listRef.current = res.datasets;
    setDatasets(res.datasets);
    return res.datasets;
  }, []);

  // Prueba los candidatos en orden. Si uno ya no existe (404), pasa al siguiente.
  const activate = useCallback(
    async (candidates) => {
      for (const id of candidates) {
        setActiveId(id);
        try {
          const res = await loadDataset(id);
          if (res === null) return [];
          if (prefsRef.current.ref.current.last_dataset_id !== id) prefsRef.current.save({ last_dataset_id: id });
          return res.files;
        } catch (e) {
          if (e.status !== 404) return [];
        }
      }
      req.current++;
      setActiveId(null);
      setDetail(EMPTY);
      setError(null);
      setLoading(false);
      return [];
    },
    [loadDataset]
  );

  const select = useCallback(
    (id) => {
      if (id == null) return activate([]);
      return activate([id, ...listRef.current.map((d) => d.dataset_id).filter((x) => x !== id)]);
    },
    [activate]
  );

  // Arranque: lista de datasets y eleccion del inicial
  const start = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const list = await refreshList();
      const saved = prefsRef.current.ref.current.last_dataset_id;
      const wanted = [preferredId, saved, (list.find((d) => d.source === "real") || {}).dataset_id, ...list.map((d) => d.dataset_id)];
      const order = [];
      wanted.forEach((id) => {
        if (id != null && list.some((d) => d.dataset_id === id) && !order.includes(id)) order.push(id);
      });
      await activate(order);
    } catch (e) {
      setError(e);
      setDatasets([]);
      setLoading(false);
    }
  }, [preferredId, refreshList, activate]);

  const startedRef = useRef(false);
  useEffect(() => {
    if (!prefsH.ready || startedRef.current) return;
    startedRef.current = true;
    start();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prefsH.ready]);

  // Tras cambiar algo en el servidor: vuelve a leer la lista y el dataset activo.
  // Si se pasa nextId, ese dataset pasa a ser el activo. Devuelve los archivos nuevos.
  const reload = useCallback(
    async (nextId) => {
      try {
        const list = await refreshList();
        let id = nextId !== undefined ? nextId : activeId;
        if (id == null || !list.some((d) => d.dataset_id === id)) id = list.length ? list[0].dataset_id : null;
        if (id == null) return activate([]);
        return activate([id, ...list.map((d) => d.dataset_id).filter((x) => x !== id)]);
      } catch (e) {
        setError(e);
        return [];
      }
    },
    [activeId, refreshList, activate]
  );

  return {
    datasets: datasets || [],
    ready: datasets !== null,
    activeId,
    dataset: detail.dataset,
    files: detail.files,
    version: detail.dataset ? detail.dataset.data_version : 0,
    loading,
    error,
    select,
    reload,
    retry: start,
  };
}
