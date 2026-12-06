import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../api/client.js";

// phase: idle | loading | done
//   progress   paso en curso: { step: generating | judging | correcting, section, correction }
//   fallbacks  avisos de cambio de modelo recibidos durante la generacion en curso
//   failure    ExplanationFailure del ultimo intento (si fallo); result puede ser su texto parcial
//   cancelled  el servidor cancelo la generacion (no fue el boton de este navegador)
const IDLE = { phase: "idle", result: null, error: null, failure: null, progress: null, fallbacks: [], cancelled: false };

// Generacion de la interpretacion. Vive en el contexto de la aplicacion para que
// siga en marcha (y su resultado se conserve) al cambiar de pestana.
//   resetKey   cuando cambia (datos, filtros o ajustes del modelo), el resultado se descarta
//   datasetId  dataset de la peticion
//   getBody    () => cuerpo de la peticion (ComparisonFilters)
//
// El backend responde con eventos (SSE): progress y fallback segun ocurren, y uno final:
// result, failure o cancelled. Una explicacion ya guardada llega como un unico result con cached_at.
export function useExplanation({ datasetId, resetKey, getBody }) {
  const [state, setState] = useState({ key: resetKey, ...IDLE });
  const run = useRef(0);
  const ctrl = useRef(null);
  const runningFor = useRef(null);
  const cacheRun = useRef(0);
  const cacheCtrl = useRef(null);
  const cancelPending = useRef(null); // peticion de cancelar en vuelo (hay que esperarla antes de generar otra vez)
  const keyRef = useRef(resetKey);
  const getBodyRef = useRef(getBody);
  keyRef.current = resetKey;
  getBodyRef.current = getBody;

  // El estado guardado solo vale para la clave con la que se creo: si cambian los datos,
  // los filtros o los ajustes, se ve como vacio sin esperar a ningun efecto.
  const view = state.key === resetKey ? state : { key: resetKey, ...IDLE };
  const viewRef = useRef(view);
  viewRef.current = view;

  const abortCacheCheck = useCallback(() => {
    cacheRun.current++;
    if (cacheCtrl.current) {
      cacheCtrl.current.abort();
      cacheCtrl.current = null;
    }
  }, []);

  // Corta la peticion en curso sin avisar al servidor (una peticion nueva ya cancela la anterior).
  const abortLocal = useCallback(() => {
    run.current++;
    abortCacheCheck();
    if (ctrl.current) {
      ctrl.current.abort();
      ctrl.current = null;
    }
    const was = runningFor.current;
    runningFor.current = null;
    return was;
  }, [abortCacheCheck]);

  // Para la peticion en curso y avisa al servidor de que la cancele.
  // Devuelve la promesa del aviso (o null si no habia nada en marcha). El aviso es una peticion aparte:
  // si una generacion nueva llegara al servidor antes que este aviso, el servidor cancelaria la nueva
  // (cancela "la ultima de ese dataset"). Por eso generate() espera a que termine.
  const stop = useCallback(() => {
    const was = abortLocal();
    if (was == null) return null;
    const p = api.cancelExplanation(was).catch(() => {});
    cancelPending.current = p;
    p.then(() => {
      if (cancelPending.current === p) cancelPending.current = null;
    });
    return p;
  }, [abortLocal]);

  // Datos, filtros o ajustes distintos: la generacion en curso ya no corresponde.
  useEffect(() => stop, [resetKey, stop]);

  // Al abrir la pestana: si ya hay una interpretacion guardada para estos datos y ajustes, se muestra
  // sin llamar a ningun modelo. Si no hay nada guardado (o falla la consulta) no se muestra nada.
  // force: tambien cuando ya hay algo en pantalla; sustituye lo que se ve por lo que hay guardado, para
  // que texto y fecha sean siempre los del servidor (se usa tras cancelar).
  const checkCached = useCallback(async ({ force = false } = {}) => {
    const cur = viewRef.current;
    if (runningFor.current != null) return;
    if (!force && (cur.phase !== "idle" || cur.result)) return;
    abortCacheCheck();
    const my = cacheRun.current;
    const key = keyRef.current;
    const c = new AbortController();
    cacheCtrl.current = c;
    try {
      const res = await api.getCachedExplanation(datasetId, getBodyRef.current(), { signal: c.signal });
      if (my !== cacheRun.current || runningFor.current != null) return;
      cacheCtrl.current = null;
      if (res && res.explanation) setState({ key, ...IDLE, phase: "done", result: res.explanation });
    } catch (e) {
      if (my === cacheRun.current) cacheCtrl.current = null;
    }
  }, [datasetId, abortCacheCheck]);

  // refresh=true: escribe una interpretacion nueva aunque haya una guardada.
  const generate = useCallback(
    async ({ refresh = false } = {}) => {
      abortLocal();
      const my = run.current;
      const key = keyRef.current;
      const c = new AbortController();
      ctrl.current = c;
      runningFor.current = datasetId;
      const mine = () => my === run.current;
      const base = (s) => (s.key === key ? s : { key, ...IDLE });
      setState((s) => ({ ...base(s), phase: "loading", error: null, failure: null, progress: null, fallbacks: [], cancelled: false }));

      // Si se acaba de cancelar otra generacion, se espera a que el servidor reciba el aviso
      if (cancelPending.current) {
        await cancelPending.current;
        if (my !== run.current) return;
      }

      const finish = (fn) => {
        ctrl.current = null;
        runningFor.current = null;
        setState((s) => ({ key, ...fn(base(s)) }));
      };

      try {
        const final = await api.streamExplanation(datasetId, getBodyRef.current(), {
          refresh,
          signal: c.signal,
          onEvent: ({ event, data }) => {
            if (!mine()) return;
            if (event === "progress") setState((s) => ({ ...s, progress: data }));
            else if (event === "fallback") setState((s) => ({ ...s, fallbacks: [...s.fallbacks, data] }));
          },
        });
        if (!mine()) return;
        if (final.event === "result") {
          finish(() => ({ ...IDLE, phase: "done", result: final.data }));
        } else if (final.event === "failure") {
          // Si se genero algo (partial) se muestra; si no, se conserva lo que hubiera antes.
          finish((s) => ({ ...IDLE, phase: "done", result: final.data.partial || s.result, failure: final.data }));
        } else {
          finish((s) => ({ ...IDLE, phase: s.result ? "done" : "idle", result: s.result, cancelled: true }));
        }
      } catch (error) {
        if (!mine() || (error && error.name === "AbortError")) return;
        finish((s) => ({ ...IDLE, phase: s.result ? "done" : "idle", result: s.result, error }));
      }
    },
    [datasetId, abortLocal]
  );

  // Cancelar: corta la lectura, avisa al servidor y vuelve al estado anterior (se sigue viendo la
  // interpretacion que hubiera antes). Una llamada al modelo que ya estaba enviada no se interrumpe,
  // pero su resultado se descarta (el servidor no lo guarda). Al terminar se vuelve a leer lo guardado,
  // asi lo que se ve coincide siempre con lo que hay en el servidor.
  const cancel = useCallback(async () => {
    const pending = stop();
    setState((s) => {
      const key = keyRef.current;
      const b = s.key === key ? s : { key, ...IDLE };
      return { ...b, phase: b.result ? "done" : "idle", progress: null, fallbacks: [], error: null, failure: null, cancelled: false };
    });
    if (pending) {
      await pending;
      checkCached({ force: true });
    }
  }, [stop, checkCached]);

  return { ...view, resetKey, generate, cancel, checkCached };
}
