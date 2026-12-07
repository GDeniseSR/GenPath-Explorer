import { useEffect, useMemo, useState } from "react";
import { api } from "../api/client.js";
import { useApp } from "../AppContext.jsx";
import { DataTable } from "../components/common.jsx";
import Help from "../components/Help.jsx";
import { useQuery } from "../hooks/useQuery.js";
import { toApiFilters } from "../lib/filters.js";
import { FIELD_LABELS, FIELD_ORDER, SIGNIFICANCE_LABELS, translateMessage } from "../lib/messages.js";
import { METRICS } from "../lib/metrics.js";
import { reloadApp, wipeBrowserState } from "../lib/resetApp.js";

const SOURCE_LABEL = { upload: "subido", real: "datos reales", demo: "demo" };

function useConfirm() {
  const { openModal, closeModal } = useApp();
  return (title, text, okLabel, onOk) =>
    openModal(
      <>
        <h3>{title}</h3>
        <p>{text}</p>
        <div className="row">
          <button className="ghost" onClick={closeModal}>
            Cancelar
          </button>
          <button
            className="primary"
            onClick={() => {
              closeModal();
              onOk();
            }}
          >
            {okLabel}
          </button>
        </div>
      </>
    );
}

export default function Datos() {
  return (
    <section className="view active">
      <DatasetsCard />
      <UploadCard />
      <FilesCard />
      <MetricsCard />
      <ResetCard />
    </section>
  );
}

// ---------------------------------------------------------------------------
// Datasets guardados en el backend
// ---------------------------------------------------------------------------
function DatasetsCard() {
  const { data, toast } = useApp();
  const confirm = useConfirm();
  const [editing, setEditing] = useState(null); // { id, name, description }
  // Si el dataset que se editaba desaparece (borrado, o borrados todos), se cierra la edicion
  useEffect(() => {
    if (editing && !data.datasets.some((d) => d.dataset_id === editing.id)) setEditing(null);
  }, [data.datasets, editing]);

  async function save() {
    try {
      await api.updateDataset(editing.id, { dataset_name: editing.name, dataset_description: editing.description });
      setEditing(null);
      await data.reload();
      toast("Dataset actualizado");
    } catch (e) {
      toast(e.message);
    }
  }
  async function remove(d) {
    try {
      await api.deleteDataset(d.dataset_id);
      await data.reload(d.dataset_id === data.activeId ? null : data.activeId);
      toast("Dataset eliminado");
    } catch (e) {
      toast(e.message);
    }
  }
  async function removeAll() {
    try {
      await api.deleteAllDatasets();
      await data.reload(null);
      toast("Datasets eliminados");
    } catch (e) {
      toast(e.message);
    }
  }

  return (
    <div className="card">
      <div className="toolbar">
        <h3 style={{ margin: 0 }}>
          Datasets
          <Help id="datasets" />
        </h3>
        <button className="dangerbtn" style={{ marginLeft: "auto" }} disabled={!data.datasets.length} onClick={() => confirm("Eliminar todos los datasets", "Se borrarán todos los datasets y sus archivos de la base de datos. No se puede deshacer.", "Eliminar todo", removeAll)}>
          Eliminar todos
        </button>
      </div>
      {!data.datasets.length && <p className="small">Todavía no hay datasets. Sube archivos más abajo para crear el primero.</p>}
      {data.datasets.map((d) => {
        const active = d.dataset_id === data.activeId;
        const isEd = editing && editing.id === d.dataset_id;
        return (
          <div key={d.dataset_id} className={"dsrow" + (active ? " active" : "")}>
            {isEd ? (
              <div className="grow toolbar" style={{ marginBottom: 0 }}>
                <input type="text" className="txt" value={editing.name} placeholder="Nombre" onChange={(e) => setEditing({ ...editing, name: e.target.value })} />
                <input type="text" className="txt" value={editing.description} placeholder="Descripción" onChange={(e) => setEditing({ ...editing, description: e.target.value })} />
              </div>
            ) : (
              <div className="grow">
                <div className="nm">{d.name}</div>
                <div className="small">
                  <span className="pill n">{SOURCE_LABEL[d.source] || d.source}</span> {d.description ? d.description + " · " : ""}
                  {d.created_at}
                </div>
              </div>
            )}
            {isEd ? (
              <>
                <button className="primary" disabled={!editing.name.trim()} onClick={save}>
                  Guardar
                </button>
                <button className="ghost" onClick={() => setEditing(null)}>
                  Cancelar
                </button>
              </>
            ) : (
              <>
                {active ? <span className="pill s">activo</span> : (
                  <button className="ghost" onClick={() => data.select(d.dataset_id)}>
                    Activar
                  </button>
                )}
                <button className="ghost" onClick={() => setEditing({ id: d.dataset_id, name: d.name, description: d.description || "" })}>
                  Renombrar
                </button>
                <button className="dangerbtn" onClick={() => confirm("Eliminar dataset", `Se eliminará “${d.name}” con todos sus archivos.`, "Eliminar", () => remove(d))}>
                  Eliminar
                </button>
              </>
            )}
          </div>
        );
      })}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Subida de archivos
// ---------------------------------------------------------------------------
function UploadCard() {
  const { data } = useApp();
  const [mode, setMode] = useState("new");
  const [name, setName] = useState("");
  const [desc, setDesc] = useState("");
  const [busy, setBusy] = useState(false);
  const [over, setOver] = useState(false);
  // { kind, text, files, datasetId, version }. datasetId/version ligan el resultado a los datos sobre los
  // que se subio: si se cambia o borra el dataset, o se corrigen/quitan archivos, el aviso ya no corresponde.
  const [res, setRes] = useState(null);
  const canAdd = data.activeId != null;
  const effMode = mode === "add" && canAdd ? "add" : "new";

  // El resultado de una subida solo vale para el dataset y la version de datos sobre los que se hizo.
  // (Sin dataset_id, por ejemplo cuando ningun archivo se pudo leer, no hay nada con lo que compararlo.)
  useEffect(() => {
    setRes((r) => (r && r.datasetId != null && (r.datasetId !== data.activeId || r.version !== data.version) ? null : r));
  }, [data.activeId, data.version]);

  // soltar un archivo fuera de la zona no debe abrirlo en el navegador
  useEffect(() => {
    const stop = (e) => e.preventDefault();
    window.addEventListener("dragover", stop);
    window.addEventListener("drop", stop);
    return () => {
      window.removeEventListener("dragover", stop);
      window.removeEventListener("drop", stop);
    };
  }, []);

  async function upload(list) {
    const files = Array.from(list || []);
    if (!files.length || busy) return;
    setBusy(true);
    setRes({ kind: "info", text: `Subiendo ${files.length} archivo(s)...` });
    try {
      const out = effMode === "add" ? await api.addFiles(data.activeId, files) : await api.importFiles(name, desc, files);
      const fresh = await data.reload(out.dataset_id == null ? undefined : out.dataset_id);
      const saved = out.files.filter((f) => f.file_id != null);
      const bad = out.files.filter((f) => f.status === "error");
      // que archivo anterior sustituye cada subida (mismo tipo celular y coleccion)
      const note = (f) => {
        if (f.file_id == null || !fresh) return null;
        const mine = fresh.find((x) => x.file_id === f.file_id);
        if (!mine) return null;
        const cur = fresh.find((x) => x.is_current && x.cell_type === mine.cell_type && x.collection === mine.collection);
        if (f.status === "error") return cur && cur.file_id !== f.file_id ? `Se sigue usando «${cur.filename}».` : null;
        const prev = fresh.filter((x) => x.file_id < f.file_id && x.status !== "error" && x.cell_type === mine.cell_type && x.collection === mine.collection);
        return prev.length ? `Sustituye a «${prev[prev.length - 1].filename}» para ${mine.cell_type} en ${mine.collection}.` : null;
      };
      out.files.forEach((f) => (f.replaceNote = note(f)));
      setRes({
        kind: bad.length ? (saved.length ? "warn" : "errbox") : "okbox",
        text:
          `${saved.length} archivo(s) guardado(s)` +
          (bad.length ? `, ${bad.length} con errores.` : ".") +
          (saved.length && !bad.length ? " Revisa el tipo celular, la colección y las columnas detectadas." : ""),
        files: out.files,
        datasetId: out.dataset_id,
        version: out.data_version,
      });
      if (effMode === "new" && out.dataset_id != null) {
        setName("");
        setDesc("");
      }
    } catch (e) {
      setRes({ kind: "errbox", text: e.message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card" data-tour="upload">
      <h3>
        Cargar datos
        <Help id="upload" />
      </h3>
      <div className="toolbar">
        <div className="seg">
          <button className={effMode === "new" ? "on" : ""} onClick={() => setMode("new")}>
            Dataset nuevo
          </button>
          <button className={effMode === "add" ? "on" : ""} disabled={!canAdd} onClick={() => setMode("add")} title={canAdd ? "" : "Primero crea o activa un dataset"}>
            Añadir al dataset activo
          </button>
        </div>
        {effMode === "new" && (
          <>
            <input type="text" className="txt" placeholder="Nombre del dataset (opcional)" value={name} onChange={(e) => setName(e.target.value)} />
            <input type="text" className="txt" placeholder="Descripción (opcional)" value={desc} onChange={(e) => setDesc(e.target.value)} />
          </>
        )}
        {effMode === "add" && data.dataset && <span className="small">Se añadirán a: <b>{data.dataset.name}</b></span>}
        <a className="ghost" style={{ marginLeft: "auto", textDecoration: "none", display: "inline-block", padding: "5px 12px", fontFamily: "var(--sans)", fontSize: 13.5 }} href={api.templateUrl} download="plantilla_gsea.csv">
          Descargar plantilla CSV
        </a>
      </div>
      <div
        className={"drop" + (over ? " over" : "")}
        onDragEnter={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragOver={(e) => {
          e.preventDefault();
          setOver(true);
        }}
        onDragLeave={(e) => {
          e.preventDefault();
          setOver(false);
        }}
        onDrop={(e) => {
          e.preventDefault();
          setOver(false);
          upload(e.dataTransfer.files);
        }}
      >
        Arrastra archivos <b>.xlsx, .xlsm, .csv, .tsv o .json</b> o{" "}
        <label>
          elige archivos
          <input
            type="file"
            multiple
            accept=".xlsx,.xlsm,.csv,.tsv,.txt,.json"
            style={{ display: "none" }}
            onChange={(e) => {
              upload(e.target.files);
              e.target.value = "";
            }}
          />
        </label>
        .<div className="small" style={{ marginTop: 6 }}>
          Mínimo: ruta, NES y una columna de significación (p ajustado, q valor o p valor). Opcional: tamaño, genes (core_enrichment).
        </div>
        <div className="small" style={{ marginTop: 6 }}>
          El tipo celular y la colección se deducen del nombre del archivo: revísalos tras subir. Si subes un archivo válido de un tipo celular y colección que ya tienen uno, el nuevo sustituye al anterior en el análisis (el anterior queda como «Reemplazado»). Un archivo con errores no sustituye a ninguno.
        </div>
      </div>
      {res && (
        <div className={res.kind}>
          {res.text}
          {res.files && (
            <ul className="fileres">
              {res.files.map((f, i) => (
                <li key={i}>
                  <b>{f.filename}</b>: {f.status === "error" ? translateMessage(f.error) : f.status === "warning" ? "guardado con avisos" : "guardado"}
                  {f.status !== "error" && f.warnings && f.warnings.length > 0 && <div className="small">{f.warnings.map(translateMessage).join(" ")}</div>}
                  {f.replaceNote && <div className="small">{f.replaceNote}</div>}
                  {f.status === "error" && f.file_id != null && <span className="small"> (se ha guardado para que puedas corregir las columnas más abajo)</span>}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Archivos del dataset activo
// ---------------------------------------------------------------------------
function FilesCard() {
  const { data, toast, ds, ver, apiFilters } = useApp();
  const confirm = useConfirm();
  const files = data.files;
  // Rutas significativas de cada archivo con los filtros actuales (sin limitar a una coleccion)
  const cq = useQuery(
    ds != null ? `filecounts|${ds}|${ver}|${JSON.stringify(apiFilters)}` : null,
    (signal) => api.getDataset(ds, toApiFilters(apiFilters), { signal }),
    { scope: `${ds}|${ver}` }
  );
  const counts = useMemo(() => {
    if (!cq.data) return null;
    const m = {};
    cq.data.files.forEach((f) => (m[f.file_id] = f.significant_count));
    return m;
  }, [cq.data]);
  const currentFor = (f) => files.find((x) => x.is_current && x.cell_type === f.cell_type && x.collection === f.collection);
  // Solo avisa si no hay otro archivo valido que se este usando para ese tipo y coleccion
  const empties = [...new Set(files.filter((f) => f.status === "error" && f.error && f.error.code === "empty_file" && !currentFor(f)).map((f) => f.cell_type))];

  async function run(fn) {
    try {
      await fn();
      await data.reload();
    } catch (e) {
      toast(e.message);
      await data.reload();
    }
  }

  return (
    <div className="card">
      <h3>
        Archivos{data.dataset ? " de " + data.dataset.name : ""}
        <Help id="files" />
      </h3>
      <div className="scroll" style={{ maxHeight: "none", overflowX: "auto" }}>
        <table id="files">
          <thead>
            <tr>
              <th className="l">Archivo</th>
              <th className="l">Tipo celular</th>
              <th className="l">Colección</th>
              <th>Filas</th>
              <th>Signif.</th>
              <th className="l">Estado</th>
              <th className="l">Columnas</th>
              <th></th>
            </tr>
          </thead>
          <tbody>
            {files.length ? (
              files.map((f) => (
                <FileRow
                  key={f.file_id}
                  file={f}
                  count={f.is_current ? (counts ? counts[f.file_id] : "…") : "—"}
                  current={currentFor(f)}
                  onPatch={(patch) => run(() => api.updateFile(f.file_id, patch))}
                  onDelete={() => confirm("Eliminar archivo", `Se eliminará “${f.filename}” del dataset.`, "Eliminar", () => run(() => api.deleteFile(f.file_id)))}
                />
              ))
            ) : (
              <tr>
                <td colSpan="8" className="small">
                  Sin archivos. Carga datos arriba.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {empties.length > 0 && <div className="warn">{empties.join(", ")}: solo cabecera, sin filas. Puede ser “ninguna ruta significativa” o un archivo mal exportado.</div>}
    </div>
  );
}

function FileRow({ file, count, current, onPatch, onDelete }) {
  const [ct, setCt] = useState(file.cell_type);
  const [co, setCo] = useState(file.collection || "");
  const [open, setOpen] = useState(file.status === "error");
  useEffect(() => setCt(file.cell_type), [file.cell_type]);
  useEffect(() => setCo(file.collection || ""), [file.collection]);

  const isEmpty = file.status === "error" && file.error && file.error.code === "empty_file";
  let status;
  if (isEmpty) status = <span className="pill o">solo cabecera</span>;
  else if (file.status === "error") status = <span className="pill e">con errores</span>;
  else if (!file.is_current) status = <span className="pill n">reemplazado</span>;
  else if (file.status === "warning") status = <span className="pill o">con avisos</span>;
  else status = <span className="pill s">cargado</span>;

  const msgs = [];
  if (file.status === "error" && current) msgs.push(`Se sigue usando «${current.filename}» para ${file.cell_type} en ${file.collection}.`);
  if (file.status !== "error" && !file.is_current && current) msgs.push(`Reemplazado por «${current.filename}»: ya no se usa en el análisis.`);
  if (file.error) msgs.push(translateMessage(file.error));
  (file.warnings || []).forEach((w) => msgs.push(translateMessage(w)));

  function commitCt() {
    const v = ct.trim();
    if (!v) return setCt(file.cell_type);
    if (v !== file.cell_type) onPatch({ cell_type: v });
  }
  function commitCo() {
    const v = co.trim();
    if (!v) return setCo(file.collection || "");
    if (v !== file.collection) onPatch({ collection: v });
  }
  const enter = (fn) => (e) => e.key === "Enter" && fn();

  const unused = file.status === "error" && !current; // sin ningun archivo valido para este tipo y coleccion
  return (
    <tr className={unused || (!file.is_current && file.status !== "error") ? "dimrow" : ""}>
      <td className="l">{file.filename}</td>
      <td className="l">
        <input className="mini" value={ct} onChange={(e) => setCt(e.target.value)} onBlur={commitCt} onKeyDown={enter(commitCt)} />
      </td>
      <td className="l">
        <input className="mini" value={co} onChange={(e) => setCo(e.target.value)} onBlur={commitCo} onKeyDown={enter(commitCo)} />
      </td>
      <td>{file.rows_read}</td>
      <td>{count}</td>
      <td className="l">
        {status}
        {file.significance_source && file.status !== "error" && file.is_current && <div className="small" style={{ marginTop: 3 }}>Significación: {SIGNIFICANCE_LABELS[file.significance_source]}</div>}
        {msgs.length > 0 && (
          <div className="small" style={{ marginTop: 3 }}>
            {msgs.map((m, i) => (
              <div key={i}>{m}</div>
            ))}
          </div>
        )}
      </td>
      <td className="l">
        <details open={open} onToggle={(e) => setOpen(e.currentTarget.open)}>
          <summary>Ver y cambiar</summary>
          <div className="maprow">
            {FIELD_ORDER.filter((k) => k in file.column_mapping).map((k) => (
              <MapSelect key={k} label={FIELD_LABELS[k] || k} value={file.column_mapping[k] || ""} headers={file.headers} onChange={(v) => onPatch({ column_mapping: { ...file.column_mapping, [k]: v || null } })} />
            ))}
          </div>
        </details>
      </td>
      <td>
        <button className="dangerbtn" title="Eliminar archivo" onClick={onDelete}>
          Quitar
        </button>
      </td>
    </tr>
  );
}

function MapSelect({ label, value, headers, onChange }) {
  return (
    <>
      <div>{label}</div>
      <select className="mini" value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">(ninguna)</option>
        {headers.map((h) => (
          <option key={h} value={h}>
            {h}
          </option>
        ))}
      </select>
    </>
  );
}

// ---------------------------------------------------------------------------
// Metricas y configuracion actual
// ---------------------------------------------------------------------------
// ---------------------------------------------------------------------------
// Borrar todos los datos: base de datos del programa (DELETE /database) y memoria de la ventana.
// Sirve cuando una version nueva se encuentra con datos antiguos guardados que no se sobrescriben.
// ---------------------------------------------------------------------------
function ResetCard() {
  const { toast } = useApp();
  const confirm = useConfirm();
  const [busy, setBusy] = useState(false);

  async function run() {
    setBusy(true);
    try {
      await api.deleteAllData();
      await wipeBrowserState();
      reloadApp();
    } catch (e) {
      setBusy(false);
      toast(e.message);
    }
  }

  return (
    <div className="card">
      <h3>
        Borrar todos los datos
        <Help id="resetAll" />
      </h3>
      <p className="small">
        Deja la aplicación como recién instalada: borra todos los datasets y archivos, las interpretaciones guardadas, los filtros guardados, los favoritos y las preferencias, y vacía la memoria de la ventana. Úsalo si tras actualizar la aplicación ves datos o ajustes antiguos que no se han actualizado.
        Las claves de API no se tocan (están en el almacén seguro del sistema; se quitan en Ajustes). Al volver a abrir la aplicación se cargan de nuevo los datos de ejemplo.
      </p>
      <button
        className="dangerbtn"
        disabled={busy}
        onClick={() =>
          confirm(
            "Borrar todos los datos",
            "Se borrará TODO lo que la aplicación tiene guardado: datasets, archivos, interpretaciones, filtros guardados, favoritos y preferencias. Después la aplicación se recargará. No se puede deshacer. Las claves de API no se borran.",
            "Borrar todo",
            run
          )
        }
      >
        {busy ? "Borrando..." : "Borrar todos los datos"}
      </button>
    </div>
  );
}

function MetricsCard() {
  const { data, selected, filters, coll } = useApp();
  const rows = [
    ...METRICS.similarity.map((m) => [m.label, "Comparar tipos (matriz y pareja)", m.desc]),
    ...METRICS.geneOverlap.map((m) => [m.label, "Genes comunes (pareja y ruta)", m.desc]),
    ...METRICS.other.map((m) => [m.label, "Panorama y Comparar tipos", m.desc]),
  ];
  const cfg = {
    dataset: data.dataset ? { id: data.dataset.dataset_id, name: data.dataset.name, data_version: data.dataset.data_version } : null,
    collection: coll,
    cell_types_selected: selected,
    max_significance_value: filters.padj,
    min_abs_enrichment_score: filters.nes,
    direction: filters.dir,
    name_query: filters.q || null,
    comparison: "dentro de cada tipo celular",
  };
  return (
    <div className="card">
      <h3>
        Métricas mostradas
        <Help id="metrics" />
      </h3>
      <p className="small">Las métricas las calcula el servidor; aquí solo se describen.</p>
      <DataTable
        columns={[
          { label: "Métrica", cls: "l", val: (r) => r[0], render: (r) => <b>{r[0]}</b> },
          { label: "Dónde se ve", cls: "l", val: (r) => r[1], render: (r) => r[1] },
          { label: "Definición", cls: "l", val: (r) => r[2], render: (r) => r[2] },
        ]}
        rows={rows}
      />
      <details>
        <summary>Configuración actual (JSON)</summary>
        <pre className="formula">{JSON.stringify(cfg, null, 2)}</pre>
      </details>
    </div>
  );
}
