import { useEffect, useRef, useState } from "react";
import { api } from "../api/client.js";
import { useApp } from "../AppContext.jsx";
import { useQuery } from "../hooks/useQuery.js";
import { analysisBody } from "../lib/filters.js";
import { fmtS, pretty } from "../lib/format.js";
import Help from "./Help.jsx";
import ShowAll, { take } from "./ShowAll.jsx";

// ---------------------------------------------------------------------------
// Ficha de gen: anotacion (HGNC) y apariciones en el core_enrichment, del backend.
// Con view.geneAll (abierta desde el buscador) usa todos los tipos actuales de la
// coleccion; si no, los seleccionados.
// ---------------------------------------------------------------------------
export function GeneDrawer() {
  const { view, model, selected, ds, ver, apiFilters, closeGene, go, geneContext, fav, toggleFav } = useApp();
  const [allApp, setAllApp] = useState(false);
  const sym = view.gene;
  useEffect(() => setAllApp(false), [sym]);
  const types = view.geneAll ? model.names : selected;
  const q = useQuery(
    sym && ds != null && types.length ? `gene|${ds}|${ver}|${model.coll}|${types.join("\u0001")}|${JSON.stringify(apiFilters)}|${sym}` : null,
    (signal) => api.analysisGeneAppearances(ds, { ...analysisBody(model.coll, types, apiFilters), gene: sym }, { signal }),
    { scope: `${ds}|${sym}` }
  );
  if (!sym) return null;
  const d = q.data;
  const ann = d && d.annotation;
  const g = geneContext(sym);
  const i = g ? g.list.indexOf(sym) : -1;
  const step = (n) => g && g.list.length && go({ gene: g.list[(i + n + g.list.length) % g.list.length] });
  const isFav = fav.genes.includes(sym);
  const links = [
    { label: "NCBI Gene", url: "https://www.ncbi.nlm.nih.gov/gene/?term=" + encodeURIComponent(sym + "[Gene Name] AND human[Organism]") },
    { label: "GeneCards", url: "https://www.genecards.org/cgi-bin/carddisp.pl?gene=" + encodeURIComponent(sym) },
  ];
  const official = ann && ann.symbol && ann.symbol.toUpperCase() !== sym.toUpperCase();
  return (
    <div className="drawer">
      <button className="ghost x" onClick={closeGene}>
        Cerrar
      </button>
      <h3>
        {sym}
        <Help id="geneDrawer" />
      </h3>
      <div className="gnav">
        {g && (
          <>
            <button className="ghost" onClick={() => step(-1)}>
              &lsaquo; Anterior
            </button>
            <button className="ghost" onClick={() => step(1)}>
              Siguiente &rsaquo;
            </button>
          </>
        )}
        <button className={"ghost star" + (isFav ? " on" : "")} onClick={() => toggleFav("genes", sym)}>
          {isFav ? "En favoritos" : "Guardar en favoritos"}
        </button>
        {g && (
          <span className="small">
            {i + 1} / {g.list.length} en {g.ctx}
          </span>
        )}
      </div>
      {q.error ? (
        <div className="errbox">
          {q.error.message}
          {q.error.status !== 404 && (
            <>
              {" "}
              <button className="linkbtn" onClick={q.retry}>
                Reintentar
              </button>
            </>
          )}
        </div>
      ) : !d ? (
        <p className="small">Cargando...</p>
      ) : (
        <div className={q.stale ? "stale" : ""}>
          {ann ? (
            <div style={{ margin: "4px 0 8px" }}>
              <div>{ann.name || "Sin nombre en la base de genes"}</div>
              {official && (
                <div className="small">
                  Símbolo oficial: <b>{ann.symbol}</b> (en tus datos aparece como {sym})
                </div>
              )}
              <div className="small">
                {ann.locus_group && <span>{ann.locus_group}</span>}
                {ann.aliases.length > 0 && <span>{ann.locus_group ? " · " : ""}Alias: {ann.aliases.join(", ")}</span>}
                {ann.prev_symbols.length > 0 && <span> · Símbolos anteriores: {ann.prev_symbols.join(", ")}</span>}
              </div>
            </div>
          ) : (
            <p className="small" style={{ margin: "4px 0 8px" }}>
              Sin anotación disponible para este gen.
            </p>
          )}
          <div className="rel">
            <b>{d.cell_type_count}</b> {d.cell_type_count === 1 ? "tipo" : "tipos"} y <b>{d.pathway_count}</b> {d.pathway_count === 1 ? "ruta incluye" : "rutas incluyen"} este gen en su core_enrichment.
            {view.geneAll && <span className="small"> Se buscó en todos los tipos de la colección.</span>}
          </div>
          <p>
            {links.map((l, k) => (
              <span key={l.label}>
                {k > 0 && <span style={{ display: "inline-block", width: 18 }}></span>}
                <a href={l.url} target="_blank" rel="noopener noreferrer">
                  {l.label}
                </a>
              </span>
            ))}
          </p>
          {d.appearances.length ? (
            <>
            <table>
              <thead>
                <tr>
                  <th className="l">Ruta</th>
                  <th className="l">Tipo</th>
                  <th>NES</th>
                  <th className="l">Estado</th>
                </tr>
              </thead>
              <tbody>
                {take(d.appearances, 60, allApp).map((a, k) => (
                  <tr key={k}>
                    <td className="l">{pretty(a.pathway_id)}</td>
                    <td className="l">{a.cell_type}</td>
                    <td>{fmtS(a.nes, 2)}</td>
                    <td className="l">{a.significant ? <span className="pill s">significativa</span> : <span className="pill n">fuera de filtros</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <ShowAll limit={60} total={d.appearances.length} what="apariciones (ruta y tipo)" all={allApp} onToggle={() => setAllApp(!allApp)} />
            </>
          ) : (
            <p className="small">No aparece en ninguna ruta.</p>
          )}
        </div>
      )}
    </div>
  );
}

// ---------------------------------------------------------------------------
// Ventana modal generica
// ---------------------------------------------------------------------------
export function Modal({ onClose, wide, children }) {
  return (
    <div className="mdl" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={"mdlbox " + (wide ? "wide" : "")}>{children}</div>
    </div>
  );
}

export function ModalHost() {
  const { modal, closeModal, palette, setPalette } = useApp();
  if (modal) return <Modal onClose={closeModal} wide={modal.wide}>{modal.node}</Modal>;
  if (palette) return <Modal onClose={() => setPalette(null)}><Palette favMode={palette === "fav"} /></Modal>;
  return null;
}

// ---------------------------------------------------------------------------
// Buscador (Ctrl+K) y favoritos
// ---------------------------------------------------------------------------
const SEARCH_LIMIT = 8;

function Palette({ favMode }) {
  const { model, fav, ds, ver, setPalette, go, openPathway, openGene } = useApp();
  const [q, setQ] = useState("");
  const [idx, setIdx] = useState(0);
  const [more, setMore] = useState(false);
  const inp = useRef(null);
  const listRef = useRef(null);
  useEffect(() => inp.current && inp.current.focus(), []);

  // Rutas y genes de toda la coleccion (sin limite de significacion, para poder
  // encontrar tambien los no significativos). Se piden al abrir y se guardan en cache.
  const names = model.names;
  const sq = useQuery(
    ds != null && names.length ? `search|${ds}|${ver}|${model.coll}|${names.join("\u0001")}` : null,
    async (signal) => {
      const body = analysisBody(model.coll, names, { padj: null, nes: 0, dir: "all", q: "" });
      const [an, genes] = await Promise.all([
        api.analysis(ds, body, { signal }),
        api.analysisGenes(ds, { ...body, min_cell_types: 1 }, { signal }),
      ]);
      const ids = new Set();
      an.cell_types.forEach((c) => c.rows.forEach((r) => ids.add(r.pathway_id)));
      return { pathways: [...ids], genes: genes.genes.map((g) => g.gene) };
    }
  );
  const pathways = sq.data ? sq.data.pathways : [];
  const genes = sq.data ? sq.data.genes : [];

  const hidden = { pw: 0, gene: 0 };
  const items = (() => {
    const ql = q.trim().toLowerCase();
    const o = [];
    if (favMode || !ql) {
      fav.pathways.forEach((id) => o.push({ k: "pw", v: id, l: pretty(id), t: "Ruta", f: true }));
      fav.genes.forEach((g) => o.push({ k: "gene", v: g, l: g, t: "Gen", f: true }));
      if (favMode && !ql) return o;
    }
    model.cts.forEach((c) => {
      if (!ql || (c.name + " " + c.short).toLowerCase().includes(ql)) o.push({ k: "ct", v: c.name, l: c.name, t: "Tipo" });
    });
    if (ql) {
      const pw = pathways.filter((id) => pretty(id).toLowerCase().includes(ql) || id.toLowerCase().includes(ql));
      const gn = genes.filter((g) => g.toLowerCase().includes(ql));
      take(pw, SEARCH_LIMIT, more).forEach((id) => o.push({ k: "pw", v: id, l: pretty(id), t: "Ruta" }));
      take(gn, SEARCH_LIMIT, more).forEach((g) => o.push({ k: "gene", v: g, l: g, t: "Gen" }));
      hidden.pw = Math.max(0, pw.length - SEARCH_LIMIT);
      hidden.gene = Math.max(0, gn.length - SEARCH_LIMIT);
    }
    return o;
  })();

  useEffect(() => {
    const on = listRef.current && listRef.current.querySelector(".on");
    if (on && on.scrollIntoView) on.scrollIntoView({ block: "nearest" });
  }, [idx]);

  function pick(it) {
    if (!it) return;
    setPalette(null);
    if (it.k === "pw") openPathway(it.v);
    else if (it.k === "gene") openGene(it.v, { scope: "all" });
    else {
      go({ a: it.v, tab: "comparar" });
      window.scrollTo(0, 0);
    }
  }

  return (
    <>
      <input
        ref={inp}
        className="txt"
        placeholder={favMode ? "Favoritos (escribe para buscar en todo)" : "Buscar ruta, gen o tipo celular…"}
        autoComplete="off"
        value={q}
        onChange={(e) => {
          setQ(e.target.value);
          setIdx(0);
          setMore(false);
        }}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown") {
            e.preventDefault();
            setIdx(Math.min(items.length - 1, idx + 1));
          } else if (e.key === "ArrowUp") {
            e.preventDefault();
            setIdx(Math.max(0, idx - 1));
          } else if (e.key === "Enter") pick(items[idx]);
        }}
      />
      <div className="pall" ref={listRef}>
        {items.length ? (
          items.map((it, i) => (
            <div key={it.k + it.v} className={"pi" + (i === idx ? " on" : "")} onClick={() => pick(it)}>
              <span className="t">{it.t}</span>
              <span>{it.l}</span>
              {it.f && <span className="fv">favorita</span>}
            </div>
          ))
        ) : favMode && !q ? (
          <p className="small">Aún no hay favoritos. Marca rutas o genes con la estrella.</p>
        ) : sq.loading ? (
          <p className="small">Cargando rutas y genes...</p>
        ) : (
          <p className="small">Sin resultados.</p>
        )}
        {(hidden.pw > 0 || hidden.gene > 0) && (
          <div className="trunc" role="status">
            {more ? (
              <span>Se muestran todas las coincidencias.</span>
            ) : (
              <span>
                <b>Vista parcial:</b> {hidden.pw > 0 && `${hidden.pw} rutas`}
                {hidden.pw > 0 && hidden.gene > 0 && " y "}
                {hidden.gene > 0 && `${hidden.gene} genes`} más que no se muestran.
              </span>
            )}
            <button type="button" className="ghost tbtn" onClick={() => setMore(!more)}>
              {more ? "Ver menos" : "Ver más resultados"}
            </button>
          </div>
        )}
        {sq.loading && items.length > 0 && <p className="small">Cargando rutas y genes...</p>}
        {sq.error && <p className="small">No se pudieron cargar rutas y genes: {sq.error.message}</p>}
      </div>
      <div className="small">Flechas para moverse, Intro para abrir, Esc para cerrar. <Help id="search" /></div>
    </>
  );
}

export function Toast() {
  const { toastMsg } = useApp();
  return toastMsg ? <div id="toast">{toastMsg}</div> : null;
}
