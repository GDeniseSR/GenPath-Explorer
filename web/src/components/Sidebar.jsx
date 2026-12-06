import { useCallback, useEffect, useState } from "react";
import { api } from "../api/client.js";
import { useApp } from "../AppContext.jsx";
import { useQuery } from "../hooks/useQuery.js";
import { analysisBody, fromPreset, toPreset } from "../lib/filters.js";
import { fmtPadj, pretty } from "../lib/format.js";
import Help from "./Help.jsx";
import NumberSlider from "./NumberSlider.jsx";

const MAX_PRESET_NAME = 60;

export default function Sidebar() {
  const { data, model, ctCounts, filters, setFilters, coll, setColl, setShowSide, openModal, closeModal, ds } = useApp();
  const { cts } = model;
  const ps = usePresets();

  function toggleCt(name, checked) {
    const next = checked ? filters.excluded.filter((n) => n !== name) : [...filters.excluded, name];
    if (cts.filter((c) => !next.includes(c.name)).length < 1) return; // minimo 1
    setFilters({ excluded: next });
  }

  return (
    <aside>
      <h2>
        Filtros
        <button className="linkbtn" title="Ocultar filtros" onClick={() => setShowSide(false)}>
          Ocultar
        </button>
      </h2>

      <div className="field" data-tour="ds">
        <label htmlFor="ds">
          Dataset
          <Help id="dataset" />
        </label>
        <select id="ds" value={data.activeId ?? ""} onChange={(e) => data.select(+e.target.value)} disabled={!data.datasets.length}>
          {!data.datasets.length && <option value="">(sin datasets)</option>}
          {data.datasets.map((d) => (
            <option key={d.dataset_id} value={d.dataset_id}>
              {d.name}
            </option>
          ))}
        </select>
      </div>

      <div className="field" data-tour="coll">
        <label htmlFor="coll">
          Colección de rutas
          <Help id="coll" />
        </label>
        <select id="coll" value={coll} onChange={(e) => setColl(e.target.value)}>
          {model.colls.map((c) => (
            <option key={c} value={c}>
              {c}
            </option>
          ))}
        </select>
      </div>

      <div className="field" data-tour="celltypes">
        <label>
          Tipos celulares
          <Help id="celltypes" />
        </label>
        <div>
          {cts.map((c) => (
            <label key={c.name} className="chk">
              <input type="checkbox" checked={!filters.excluded.includes(c.name)} onChange={(e) => toggleCt(c.name, e.target.checked)} /> {c.name} ({ctCounts ? ctCounts[c.name] ?? 0 : "…"})
            </label>
          ))}
        </div>
        <div className="hint">Mínimo 1. Entre paréntesis: rutas significativas con los filtros actuales.</div>
      </div>

      <div data-tour="thresholds">
        <NumberSlider
          id="padj"
          label="Significación máxima"
          helpId="padj"
          value={filters.padj}
          min={0.001}
          max={0.25}
          step={0.001}
          show={fmtPadj}
          nullLabel="sin límite"
          onChange={(v) => setFilters({ padj: v })}
          hint="Se aplica a la columna de significación de cada archivo (p ajustado, q valor o p valor). Escribe el número o mueve el deslizable."
        />
        <NumberSlider
          id="nes"
          label="|NES| mínimo"
          helpId="nes"
          value={+filters.nes}
          min={0}
          max={3}
          step={0.1}
          show={(v) => (+v).toFixed(1)}
          onChange={(v) => setFilters({ nes: v })}
        />
      </div>
      <div data-tour="more-filters">
      <div className="field">
        <label htmlFor="dir">
          Sentido
          <Help id="dir" />
        </label>
        <select id="dir" value={filters.dir} onChange={(e) => setFilters({ dir: e.target.value })}>
          <option value="all">Enriquecidas y suprimidas</option>
          <option value="up">Solo enriquecidas (NES +)</option>
          <option value="down">Solo suprimidas (NES -)</option>
        </select>
      </div>
      <div className="field">
        <label htmlFor="q">
          Filtrar rutas por nombre
          <Help id="q" />
        </label>
        <input type="text" id="q" placeholder="por ejemplo, interferón" value={filters.q} onChange={(e) => setFilters({ q: e.target.value })} />
      </div>
      <div className="field">
        <label htmlFor="maxRows">
          Rutas en el mapa
          <Help id="maxRows" />
        </label>
        <select id="maxRows" value={filters.maxRows} onChange={(e) => setFilters({ maxRows: +e.target.value })}>
          <option value="20">20</option>
          <option value="40">40</option>
          <option value="80">80</option>
          <option value="500">Todas</option>
        </select>
        <label className="chk">
          <input type="checkbox" checked={filters.showNS} onChange={(e) => setFilters({ showNS: e.target.checked })} /> Incluir rutas no significativas
        </label>
      </div>
      </div>

      <div data-tour="presets">
      <Presets ps={ps} />

      <div className="field cmpbox">
        <label>
          Comparar filtros guardados
          <Help id="ab" />
        </label>
        <div className="hint" style={{ marginTop: 0 }}>
          Elige dos cualesquiera entre tus filtros guardados (o los actuales) y mira qué rutas salen con cada uno.
        </div>
        <button
          className="ghost"
          style={{ marginTop: 8 }}
          disabled={!ps.presets || !Object.keys(ps.presets).length || ds == null}
          onClick={() => openModal(<CompareFiltersModal presets={ps.presets} close={closeModal} />, { wide: true })}
        >
          Comparar filtros...
        </button>
        {ps.presets && !Object.keys(ps.presets).length && <div className="hint">Guarda al menos un filtro con nombre para poder compararlo.</div>}
      </div>
      </div>
      <p className="hint">NES + = enriquecida, NES - = suprimida.</p>
    </aside>
  );
}

// ---------------------------------------------------------------------------
// Filtros guardados (backend: /filter-presets). Cada uno tiene un nombre. Aplicar uno solo cambia
// los filtros: no toca la coleccion ni los tipos celulares.
// ---------------------------------------------------------------------------
function usePresets() {
  const [presets, setPresets] = useState(null); // null = cargando
  const [error, setError] = useState(null);
  const load = useCallback(async () => {
    try {
      const res = await api.getFilterPresets();
      setPresets(res.presets);
      setError(null);
    } catch (e) {
      setError(e.message);
      setPresets((p) => p || {});
    }
  }, []);
  useEffect(() => {
    load();
  }, [load]);
  return { presets, error, load };
}

const sortNames = (obj) => Object.keys(obj || {}).sort((a, b) => a.localeCompare(b, undefined, { sensitivity: "base" }));

// Devuelve el problema de un nombre de filtro guardado, o "" si es valido
function nameProblem(name) {
  const clean = name.trim();
  if (!clean) return "";
  if (/[\/\\]/.test(clean)) return "El nombre no puede llevar barras (/ o \\).";
  if (clean === "." || clean === "..") return "Ese nombre no es válido.";
  if ([...clean].length > MAX_PRESET_NAME) return `Máximo ${MAX_PRESET_NAME} caracteres.`;
  return "";
}

function Presets({ ps }) {
  const { filters, setFilters, toast, openModal, closeModal } = useApp();
  const { presets, error, load } = ps;
  const [name, setName] = useState("");
  const [sel, setSel] = useState("");

  const names = sortNames(presets);
  const clean = name.trim();
  const problem = nameProblem(name);

  async function doSave() {
    try {
      await api.putFilterPreset(clean, toPreset(filters));
      toast(`Filtros guardados: ${clean}`);
      setName("");
      setSel(clean);
      load();
    } catch (e) {
      toast(e.message);
    }
  }
  function save() {
    if (!clean || problem) return;
    if (presets && clean in presets) {
      openModal(
        <>
          <h3>Sustituir filtros guardados</h3>
          <p>Ya existe un filtro guardado llamado «{clean}». ¿Quieres sustituirlo por los filtros actuales?</p>
          <div className="row">
            <button className="ghost" onClick={closeModal}>
              Cancelar
            </button>
            <button
              className="primary"
              onClick={() => {
                closeModal();
                doSave();
              }}
            >
              Sustituir
            </button>
          </div>
        </>
      );
    } else doSave();
  }
  function apply() {
    if (!sel || !presets[sel]) return;
    setFilters(fromPreset(presets[sel]));
    toast(`Filtros aplicados: ${sel}`);
  }
  async function remove() {
    if (!sel) return;
    try {
      await api.deleteFilterPreset(sel);
      toast(`Filtros eliminados: ${sel}`);
      setSel("");
      load();
    } catch (e) {
      toast(e.message);
      load();
    }
  }
  function rename() {
    if (!sel || !presets[sel]) return;
    openModal(
      <RenameModal
        oldName={sel}
        names={names}
        close={closeModal}
        onDone={async (newName) => {
          // El backend no tiene "renombrar": se guarda con el nombre nuevo y se borra el viejo.
          try {
            await api.putFilterPreset(newName, presets[sel]);
            await api.deleteFilterPreset(sel);
            toast(`Filtros renombrados: ${newName}`);
            setSel(newName);
          } catch (e) {
            toast(e.message);
          }
          load();
        }}
      />
    );
  }

  return (
    <div className="field cmpbox">
      <label>
        Filtros guardados
        <Help id="presets" />
      </label>
      {error && <div className="hint">No se pudieron leer: {error}</div>}
      {names.length > 0 ? (
        <>
          <select aria-label="Filtros guardados" value={sel} onChange={(e) => setSel(e.target.value)}>
            <option value="">(elige uno)</option>
            {names.map((n) => (
              <option key={n} value={n}>
                {n}
              </option>
            ))}
          </select>
          {sel && presets[sel] && <div className="hint">{describePreset(presets[sel])}</div>}
          <div className="toolbar" style={{ marginTop: 6 }}>
            <button className="ghost" disabled={!sel} onClick={apply}>
              Aplicar
            </button>
            <button className="ghost" disabled={!sel} onClick={rename}>
              Renombrar
            </button>
            <button className="dangerbtn" disabled={!sel} onClick={remove}>
              Eliminar
            </button>
          </div>
        </>
      ) : (
        presets && !error && <div className="hint">Todavía no hay filtros guardados.</div>
      )}
      <input type="text" aria-label="Nombre del filtro" placeholder="Nombre para guardar los actuales" maxLength={MAX_PRESET_NAME * 2} value={name} onChange={(e) => setName(e.target.value)} style={{ marginTop: 8 }} />
      {problem && <div className="hint">{problem}</div>}
      <button className="ghost" style={{ marginTop: 6 }} disabled={!clean || !!problem} onClick={save}>
        Guardar filtros actuales
      </button>
    </div>
  );
}

function RenameModal({ oldName, names, close, onDone }) {
  const [value, setValue] = useState(oldName);
  const clean = value.trim();
  let problem = nameProblem(value);
  if (!problem && clean !== oldName && names.some((n) => n.toLowerCase() === clean.toLowerCase() && n !== oldName)) problem = "Ya hay un filtro guardado con ese nombre.";
  const ok = !!clean && !problem && clean !== oldName;
  const go = () => {
    if (!ok) return;
    close();
    onDone(clean);
  };
  return (
    <>
      <h3>Renombrar filtros guardados</h3>
      <p className="small">Nombre actual: «{oldName}»</p>
      <input
        type="text"
        className="txt"
        autoFocus
        aria-label="Nombre nuevo"
        value={value}
        maxLength={MAX_PRESET_NAME * 2}
        onChange={(e) => setValue(e.target.value)}
        onKeyDown={(e) => e.key === "Enter" && go()}
        style={{ width: "100%" }}
      />
      {problem && <div className="hint">{problem}</div>}
      <div className="row">
        <button className="ghost" onClick={close}>
          Cancelar
        </button>
        <button className="primary" disabled={!ok} onClick={go}>
          Renombrar
        </button>
      </div>
    </>
  );
}

// Un filtro guardado (nombres del backend) en una linea de texto
function describePreset(p) {
  const sig = p.max_significance_value == null ? "sin límite de signif." : "signif. ≤ " + p.max_significance_value;
  const dir = p.direction === "up" ? "enriquecidas" : p.direction === "down" ? "suprimidas" : "ambos sentidos";
  return `${sig}, |NES| ≥ ${(+(p.min_abs_enrichment_score ?? 0)).toFixed(1)}, ${dir}${p.name_query ? `, nombre “${p.name_query}”` : ""}`;
}

const CURRENT = "\u0000current";
const short = (t, n = 28) => (t.length > n ? t.slice(0, n - 1) + "…" : t);

// Que rutas son significativas con un juego de filtros, con otro, o con ambos.
// Se pueden comparar dos filtros guardados cualesquiera (o uno guardado y los actuales).
// Los dos lados usan la coleccion y los tipos celulares marcados ahora; solo cambian los filtros.
function CompareFiltersModal({ presets, close }) {
  const { filters, openPathway, ds, ver, model, selected } = useApp();
  const names = sortNames(presets);
  const [left, setLeft] = useState(CURRENT);
  const [right, setRight] = useState(names[0] ? "p:" + names[0] : CURRENT);

  const options = [[CURRENT, "Filtros actuales (sin guardar)"], ...names.map((n) => ["p:" + n, n])];
  const label = (v) => (options.find((o) => o[0] === v) || [v, v])[1];
  const resolve = (v) => (v === CURRENT ? { padj: filters.padj, nes: filters.nes, dir: filters.dir, q: filters.q } : presets[v.slice(2)] ? fromPreset(presets[v.slice(2)]) : null);
  const fl = resolve(left);
  const fr = resolve(right);
  const same = left === right;
  const ok = !!(fl && fr) && !same;

  const q = useQuery(
    ok ? `ab|${ds}|${ver}|${model.coll}|${selected.join("\u0001")}|${JSON.stringify([fl, fr])}` : null,
    async (signal) => {
      const run = (f) => api.analysis(ds, analysisBody(model.coll, selected, f), { signal });
      const [a, b] = await Promise.all([run(fl), run(fr)]);
      const ids = (r) => new Set(r.patterns.map((p) => p.pathway_id));
      return { A: ids(a), B: ids(b) };
    }
  );

  const A = q.data ? q.data.A : new Set();
  const B = q.data ? q.data.B : new Set();
  const onlyA = [...A].filter((x) => !B.has(x));
  const both = [...A].filter((x) => B.has(x));
  const onlyB = [...B].filter((x) => !A.has(x));
  const col = (title, list) => (
    <div>
      <h3>
        {title} ({list.length})
      </h3>
      <div className="scroll" style={{ maxHeight: "calc(40 * var(--vh, 1vh))", padding: "6px 8px" }}>
        {list.length ? (
          list.map((id) => (
            <div
              key={id}
              className="rel glink"
              onClick={() => {
                close();
                openPathway(id);
              }}
            >
              {pretty(id)}
            </div>
          ))
        ) : (
          <span className="small">Ninguna</span>
        )}
      </div>
    </div>
  );
  const pick = (value, set, other) => (
    <select value={value} onChange={(e) => set(e.target.value)}>
      {options.map(([v, text]) => (
        <option key={v} value={v} disabled={v === other}>
          {text}
        </option>
      ))}
    </select>
  );
  return (
    <>
      <h3>Comparar filtros guardados</h3>
      <div className="grid2">
        <div className="field">
          <label>Filtros 1</label>
          {pick(left, setLeft, right)}
          {fl && <div className="hint">{describePreset(toPreset(fl))}</div>}
        </div>
        <div className="field">
          <label>Filtros 2</label>
          {pick(right, setRight, left)}
          {fr && <div className="hint">{describePreset(toPreset(fr))}</div>}
        </div>
      </div>
      <p className="small">
        Los dos lados usan la colección {model.coll} y los {selected.length} {selected.length === 1 ? "tipo celular marcado" : "tipos celulares marcados"} ahora; solo cambian los filtros.
      </p>
      {same ? (
        <p className="small">Elige dos filtros distintos.</p>
      ) : q.error ? (
        <div className="errbox">
          {q.error.message}{" "}
          <button className="linkbtn" onClick={q.retry}>
            Reintentar
          </button>
        </div>
      ) : q.loading || !q.data ? (
        <p className="small">Calculando...</p>
      ) : (
        <div className="grid2" style={{ gridTemplateColumns: "repeat(3,1fr)" }}>
          {col(`Solo con «${short(label(left))}»`, onlyA)}
          {col("Con ambos", both)}
          {col(`Solo con «${short(label(right))}»`, onlyB)}
        </div>
      )}
      <p style={{ textAlign: "right" }}>
        <button className="ghost" onClick={close}>
          Cerrar
        </button>
      </p>
    </>
  );
}
