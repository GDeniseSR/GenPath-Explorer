import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import { api } from "./api/client.js";
import { useData } from "./hooks/useData.js";
import { useExplanation } from "./hooks/useExplanation.js";
import { useExplanationSettings } from "./hooks/useExplanationSettings.js";
import { usePreferences } from "./hooks/usePreferences.js";
import { useDebounced, useQuery } from "./hooks/useQuery.js";
import { DEFAULT_FILTERS, analysisBody, filtersKey, toApiFilters } from "./lib/filters.js";
import { copyText } from "./lib/clipboard.js";
import { applyZoom, clampZoom, stepZoom } from "./lib/uiZoom.js";
import { helpIsOpen } from "./lib/helpState.js";
import { TABS, decodeHash, encodeHash } from "./lib/hash.js";
import { buildModel, resolvePair, shapeAnalysis } from "./lib/shape.js";
import { ensurePretty, prettyVersion, subscribePretty } from "./lib/prettyNames.js";

const Ctx = createContext(null);
export const useApp = () => useContext(Ctx);

const sameView = (a, b) =>
  a.tab === b.tab &&
  a.pw === b.pw &&
  a.a === b.a &&
  a.b === b.b &&
  (a.gene || null) === (b.gene || null) &&
  !!a.geneAll === !!b.geneAll;

export function AppProvider({ children }) {
  const initial = useMemo(() => decodeHash(window.location.hash), []);
  const prefsH = usePreferences();
  const { prefs } = prefsH;
  const data = useData(initial.ds, prefsH);
  const explSettings = useExplanationSettings();
  // Cuando llegan nombres de rutas nuevos, la interfaz se vuelve a dibujar con ellos
  const prettyV = useSyncExternalStore(subscribePretty, prettyVersion);

  // ---------------- tema (preferencia guardada en el backend; null = el del sistema)
  const [systemDark, setSystemDark] = useState(() => !!(window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches));
  useEffect(() => {
    if (!window.matchMedia) return undefined;
    const mq = window.matchMedia("(prefers-color-scheme: dark)");
    const on = (e) => setSystemDark(e.matches);
    if (mq.addEventListener) mq.addEventListener("change", on);
    return () => mq.removeEventListener && mq.removeEventListener("change", on);
  }, []);
  const theme = prefs.theme || (systemDark ? "dark" : "light");
  const setTheme = useCallback((t) => prefsH.save({ theme: t }), [prefsH.save]);
  const [printing, setPrinting] = useState(false);
  const effTheme = printing ? "light" : theme;
  const dark = effTheme === "dark";
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", effTheme);
  }, [effTheme]);
  useEffect(() => {
    const b = () => setPrinting(true);
    const a = () => setPrinting(false);
    window.addEventListener("beforeprint", b);
    window.addEventListener("afterprint", a);
    return () => {
      window.removeEventListener("beforeprint", b);
      window.removeEventListener("afterprint", a);
    };
  }, []);

  // ---------------- zoom de la interfaz (preferencia guardada en el backend)
  const zoom = clampZoom(prefs.zoom);
  useEffect(() => {
    applyZoom(printing ? 1 : zoom);
  }, [zoom, printing]);

  // ---------------- filtros
  const [coll, setColl] = useState(initial.coll || "");
  const [filters, setFiltersState] = useState({ ...DEFAULT_FILTERS, ...initial.filters });
  const setFilters = useCallback(
    (patch) => setFiltersState((f) => ({ ...f, ...(typeof patch === "function" ? patch(f) : patch) })),
    []
  );
  const [simMetric, setSimMetric] = useState("jaccard_signed");
  const [showSide, setShowSide] = useState(true);

  // ---------------- colecciones y tipos celulares (archivos actuales del dataset)
  const model = useMemo(() => buildModel(data.files, coll), [data.files, coll]);
  const hasData = model.cts.length > 0;

  // al cambiar de dataset o de coleccion se restablece la seleccion de tipos
  const firstModel = useRef(true);
  const lastKey = useRef(null);
  useEffect(() => {
    if (!model.cts.length) return;
    const key = data.activeId + "|" + model.coll;
    if (lastKey.current !== key) {
      const keepHash = firstModel.current && initial.hasEx;
      firstModel.current = false;
      lastKey.current = key;
      if (!keepHash) setFilters({ excluded: [] });
    } else {
      // mismos datos con cambios (por ejemplo un nombre de tipo): se quitan nombres que ya no existen
      setFilters((f) => {
        const ex = f.excluded.filter((n) => model.names.includes(n));
        if (ex.length >= model.names.length) return { excluded: [] };
        return ex.length === f.excluded.length ? {} : { excluded: ex };
      });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [model]);
  // la coleccion real puede diferir de la pedida (por ejemplo al cambiar de dataset)
  useEffect(() => {
    if (model.coll && model.coll !== coll) setColl(model.coll);
  }, [model.coll, coll]);

  // Tipos que se envian al backend: los no excluidos (siempre al menos uno)
  const selected = useMemo(() => {
    const s = model.names.filter((n) => !filters.excluded.includes(n));
    return s.length ? s : model.names;
  }, [model.names, filters.excluded]);

  // ---------------- peticiones al backend
  // El dataset de las peticiones es el de los archivos cargados, no el que se esta activando.
  const ds = data.dataset ? data.dataset.dataset_id : null;
  const ver = data.version;
  const apiFilters = useMemo(
    () => ({ padj: filters.padj, nes: filters.nes, dir: filters.dir, q: filters.q }),
    [filters.padj, filters.nes, filters.dir, filters.q]
  );
  // Un solo retraso para el analisis principal, los recuentos de la barra lateral y las ayudas
  const dFilters = useDebounced(apiFilters, 350);
  const fKey = filtersKey(dFilters);
  const scope = `${ds}|${ver}|${model.coll}|${selected.join("\u0001")}`;
  const ready = hasData && ds != null;

  // Analisis principal: filas, patrones y similitud
  const aq = useQuery(
    ready ? `analysis|${scope}|${fKey}` : null,
    async (signal) => {
      const res = await api.analysis(ds, analysisBody(model.coll, selected, dFilters), { signal });
      // Los nombres legibles de las rutas se piden al servidor antes de mostrar el resultado
      await ensurePretty(res.cell_types.flatMap((c) => c.rows.map((r) => r.pathway_id)));
      return res;
    },
    { scope }
  );
  const an = useMemo(() => (aq.data ? shapeAnalysis(aq.data) : null), [aq.data]);

  // Recuentos de la barra lateral: rutas significativas de cada archivo actual de la coleccion
  const cq = useQuery(
    ready ? `counts|${ds}|${ver}|${model.coll}|${fKey}` : null,
    (signal) => api.getDataset(ds, { collection: model.coll, ...toApiFilters(dFilters) }, { signal }),
    { scope: `${ds}|${ver}|${model.coll}` }
  );
  const ctCounts = useMemo(() => {
    if (!cq.data) return null;
    const m = {};
    cq.data.files.filter((f) => f.is_current).forEach((f) => (m[f.cell_type] = f.significant_count));
    return m;
  }, [cq.data]);

  // ---------------- navegacion (pestana, ruta, pareja, gen) con historial
  const [view, setView] = useState({
    tab: "panorama",
    pw: "",
    a: null,
    b: null,
    gene: null,
    geneAll: false,
    ...initial.view,
  });
  const viewRef = useRef(view);
  const posRef = useRef(0);
  const maxRef = useRef(0);
  const [, setTick] = useState(0);
  const filtersRef = useRef(filters);
  filtersRef.current = filters;
  const collRef = useRef(coll);
  collRef.current = model.coll || coll;
  const dsRef = useRef(null);
  dsRef.current = ds;

  const hashNow = (v) => encodeHash(v, filtersRef.current, collRef.current, dsRef.current);

  useEffect(() => {
    try {
      window.history.replaceState({ gp: 0, view: viewRef.current }, "", "#" + hashNow(viewRef.current));
    } catch (e) {
      /* sin historial */
    }
    const onPop = (e) => {
      const s = e.state;
      if (s && s.view) {
        posRef.current = s.gp;
        viewRef.current = s.view;
        setView(s.view);
        setTick((t) => t + 1);
      }
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const go = useCallback((patch, opts = {}) => {
    const cur = viewRef.current;
    const next = { ...cur, ...patch };
    if (sameView(cur, next)) return;
    viewRef.current = next;
    setView(next);
    try {
      if (opts.replace) {
        window.history.replaceState({ gp: posRef.current, view: next }, "", "#" + hashNow(next));
      } else {
        posRef.current += 1;
        maxRef.current = posRef.current;
        window.history.pushState({ gp: posRef.current, view: next }, "", "#" + hashNow(next));
      }
    } catch (e) {
      /* sin historial */
    }
    setTick((t) => t + 1);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Al cambiar a otro dataset la ficha de gen abierta ya no corresponde (el gen puede no existir en el nuevo)
  const lastDs = useRef(null);
  useEffect(() => {
    if (ds == null) return;
    if (lastDs.current != null && lastDs.current !== ds && viewRef.current.gene) go({ gene: null, geneAll: false }, { replace: true });
    lastDs.current = ds;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ds]);

  const goTab = useCallback(
    (tab) => {
      go({ tab });
      window.scrollTo(0, 0);
    },
    [go]
  );
  const openPathway = useCallback(
    (id) => {
      go({ pw: id, tab: "ruta" });
      window.scrollTo(0, 0);
    },
    [go]
  );
  // Tipo celular (desde un enlace del texto de la interpretacion): se abre en Comparar tipos como tipo A
  const openCellType = useCallback(
    (name) => {
      go({ tab: "comparar", a: name });
      window.scrollTo(0, 0);
    },
    [go]
  );
  // Pestana Guia; section: parte de la guia a la que se baja (null = el principio)
  const [guideSection, setGuideSection] = useState(null);
  const openGuide = useCallback(
    (section) => {
      setGuideSection(section || null);
      setModal(null);
      setPalette(null);
      go({ tab: "guia", gene: null });
      window.scrollTo(0, 0);
    },
    [go]
  );
  // opts.scope === "all": la ficha usa todos los tipos actuales de la coleccion (buscador).
  // Sin opciones, usa los tipos seleccionados.
  const openGene = useCallback((g, opts = {}) => go({ gene: g, geneAll: opts.scope === "all" }), [go]);
  const closeGene = useCallback(() => go({ gene: null, geneAll: false }), [go]);
  const goBack = () => window.history.back();
  const goFwd = () => window.history.forward();
  const canBack = posRef.current > 0;
  const canFwd = posRef.current < maxRef.current;

  // ruta por defecto: la primera de los patrones (o la primera de la lista)
  const lastPwScope = useRef(null);
  useEffect(() => {
    if (!an) return;
    const sk = ds + "|" + model.coll;
    const first = (an.patterns[0] && an.patterns[0].pathway_id) || an.pathwayIds[0] || "";
    if (!view.pw) {
      if (first) go({ pw: first }, { replace: true });
    } else if (lastPwScope.current !== null && lastPwScope.current !== sk && !an.pathwayIds.includes(view.pw)) {
      go({ pw: first }, { replace: true });
    }
    lastPwScope.current = sk;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [an]);

  // pareja a comparar: entre los tipos seleccionados
  const pair = useMemo(() => resolvePair(selected, view.a, view.b), [selected, view.a, view.b]);
  const setPair = useCallback(
    (which, name) => {
      let a = pair.a;
      let b = pair.b;
      if (which === "a") {
        a = name;
        if (b === a) b = selected.find((n) => n !== a) || b;
      } else {
        b = name;
        if (a === b) a = selected.find((n) => n !== b) || a;
      }
      go({ a, b });
    },
    [selected, pair, go]
  );

  // ---------------- favoritos (preferencias del backend: { pathways, genes })
  const fav = prefs.favourites;
  const toggleFav = useCallback(
    (kind, id) =>
      prefsH.save((p) => {
        const cur = p.favourites[kind] || [];
        const list = cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id];
        return { favourites: { ...p.favourites, [kind]: list } };
      }),
    [prefsH.save]
  );

  // ---------------- modal y aviso
  const [modal, setModal] = useState(null);
  const openModal = useCallback((node, opts = {}) => setModal({ node, wide: !!opts.wide, key: Math.random() }), []);
  const closeModal = useCallback(() => setModal(null), []);
  const [toastMsg, setToastMsg] = useState(null);
  const toastTimer = useRef(null);
  const toast = useCallback((m) => {
    setToastMsg(m);
    clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(() => setToastMsg(null), 2200);
  }, []);

  // ---------------- interpretacion (se descarta si cambian los datos o los filtros)
  // Tambien se descarta si cambian los ajustes del modelo: el backend guarda cada interpretacion
  // segun generador, juez, correcciones y modelos de respaldo, asi que una antigua no vale.
  const es = explSettings.settings;
  const explKey = es ? JSON.stringify([es.generator, es.use_judge ? es.judge : null, es.max_corrections, es.use_fallback]) : "";
  const interp = useExplanation({
    datasetId: ds,
    resetKey: `${scope}|${fKey}|${explKey}`,
    getBody: () => analysisBody(model.coll, selected, dFilters),
  });

  // ---------------- funciones de ayuda
  const resetFilters = useCallback(() => {
    setFilters({ ...DEFAULT_FILTERS, excluded: [] });
  }, [setFilters]);

  const copyLink = useCallback(() => {
    const u = window.location.href.split("#")[0] + "#" + hashNow(viewRef.current);
    copyText(u).then((ok) => (ok ? toast("Enlace copiado") : window.prompt("Copia el enlace:", u)));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [toast]);

  // Zoom: dir 1 acerca, -1 aleja, 0 vuelve al 100 %
  const zoomRef = useRef(zoom);
  zoomRef.current = zoom;
  const changeZoom = useCallback(
    (dir) => {
      const next = dir === 0 ? 1 : stepZoom(dir);
      if (next !== zoomRef.current) prefsH.save({ zoom: next });
      toast("Zoom " + Math.round(next * 100) + " %");
    },
    [prefsH.save, toast]
  );

  // Lista de genes por la que se navega con Anterior / Siguiente en la ficha.
  // La registra la vista que tiene una lista (Ruta o Genes). Desde el buscador no hay lista.
  const [geneCtx, setGeneCtx] = useState({ list: [], label: "" });
  const geneContext = useCallback(
    (sym) => {
      if (view.geneAll || !geneCtx.list.includes(sym)) return null;
      return { list: geneCtx.list, ctx: geneCtx.label };
    },
    [view.geneAll, geneCtx]
  );

  // ---------------- atajos de teclado
  const latest = useRef({});
  latest.current = { view, modal, an, geneContext, go, goTab, openGene, closeModal, openGuide, changeZoom };
  const [palette, setPalette] = useState(null); // null | "search" | "fav"
  const [tourStep, setTourStep] = useState(null);
  const modalOpen = !!modal || palette !== null || tourStep !== null;
  const latestModalOpen = useRef(false);
  latestModalOpen.current = modalOpen;

  useEffect(() => {
    const onKey = (e) => {
      const L = latest.current;
      const t = e.target;
      const typing = t && /^(INPUT|SELECT|TEXTAREA)$/.test(t.tagName);
      if ((e.ctrlKey || e.metaKey) && String(e.key).toLowerCase() === "k") {
        e.preventDefault();
        setPalette("search");
        return;
      }
      // Zoom: Ctrl/Cmd + (o =), Ctrl/Cmd -, Ctrl/Cmd 0. Funciona siempre, tambien al escribir.
      if ((e.ctrlKey || e.metaKey) && !e.altKey) {
        const plus = e.key === "+" || e.key === "=" || e.code === "NumpadAdd";
        const minus = e.key === "-" || e.key === "_" || e.code === "NumpadSubtract";
        const zero = e.key === "0" || e.code === "Numpad0";
        if (plus || minus || zero) {
          e.preventDefault();
          L.changeZoom(plus ? 1 : minus ? -1 : 0);
          return;
        }
      }
      if (e.key === "Escape") {
        if (helpIsOpen()) return; // la ayuda "?" abierta se cierra sola
        if (latestModalOpen.current) {
          setModal(null);
          setPalette(null);
          setTourStep(null);
          e.stopPropagation();
        } else if (L.view.gene) L.go({ gene: null, geneAll: false });
        return;
      }
      if (latestModalOpen.current || typing || e.ctrlKey || e.metaKey || e.altKey) return;
      if (/^[1-7]$/.test(e.key)) L.goTab(TABS[+e.key - 1]);
      else if (e.key === "?") L.openGuide();
      else if (e.key === "/") {
        e.preventDefault();
        setPalette("search");
      } else if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        const d = e.key === "ArrowRight" ? 1 : -1;
        if (L.view.gene) {
          const g = L.geneContext(L.view.gene);
          if (!g) return;
          const i = g.list.indexOf(L.view.gene);
          if (g.list.length) L.go({ gene: g.list[(i + d + g.list.length) % g.list.length] });
        } else if (L.view.tab === "ruta" && L.an) {
          const ops = L.an.pathwayIds;
          const i = ops.indexOf(L.view.pw);
          if (i >= 0 && ops.length) L.go({ pw: ops[(i + d + ops.length) % ops.length] });
        }
      }
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, []);

  // Recorrido interactivo: se abre solo la primera vez que se ejecuta la aplicacion. La marca
  // "tour_seen" se guarda en las preferencias del backend (ya no hay nada en localStorage).
  // No se abre al entrar desde un enlace compartido. Despues solo se abre desde la Guia.
  useEffect(() => {
    if (!prefsH.ready || initial.found || prefsH.ref.current.tour_seen) return undefined;
    const t = setTimeout(() => setTourStep(0), 900);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [prefsH.ready]);
  useEffect(() => {
    if (tourStep !== null && !prefsH.ref.current.tour_seen) prefsH.save({ tour_seen: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tourStep]);

  const loadedAt = useMemo(() => new Date(), [data.activeId, data.version]);

  const value = {
    data, prefs, savePrefs: prefsH.save,
    theme, setTheme, dark,
    coll: model.coll, setColl, filters, setFilters, resetFilters, simMetric, setSimMetric,
    showSide, setShowSide,
    model, selected, hasData, ds, ver, scope,
    apiFilters: dFilters, // los filtros que se envian al servidor (con retraso)
    an, aq, ctCounts, countsLoading: cq.loading,
    view, go, goTab, openGuide, guideSection, openPathway, openCellType, openGene, closeGene, goBack, goFwd, canBack, canFwd,
    pair, setPair,
    fav, toggleFav,
    modal, openModal, closeModal, toast, toastMsg,
    palette, setPalette, tourStep, setTourStep,
    interp, explSettings,
    copyLink, geneContext, setGeneCtx, loadedAt,
    zoom, changeZoom,
    prettyNames: prettyV, // solo para que las vistas se redibujen cuando llegan nombres nuevos
  };
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}
