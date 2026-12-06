import { useEffect, useMemo, useState } from "react";
import { api } from "../api/client.js";
import { useApp } from "../AppContext.jsx";
import { AnalysisGate, GeneLink, QueryNote } from "../components/common.jsx";
import { useQuery } from "../hooks/useQuery.js";
import { analysisBody } from "../lib/filters.js";
import { pretty } from "../lib/format.js";
import Help from "../components/Help.jsx";
import ShowAll from "../components/ShowAll.jsx";

export default function Genes() {
  return (
    <AnalysisGate>
      <Content />
    </AnalysisGate>
  );
}

// Colecciones grandes (mas de 100 rutas): por defecto solo genes en 2 o mas tipos.
const BIG_COLLECTION = 100;
const GENE_LIMIT = 80;
const PATHWAY_LIMIT = 5;

function Content() {
  const { model, selected, an, ds, ver, apiFilters, setGeneCtx } = useApp();
  const [search, setSearch] = useState("");
  const [sort, setSort] = useState(null);
  const [multi, setMulti] = useState(null); // null: automatico segun el tamano de la coleccion
  const [allGenes, setAllGenes] = useState(false); // Ver todo: sin el limite de filas
  const canMulti = selected.length >= 2;
  const onlyMulti = canMulti && (multi == null ? an.pathwayIds.length > BIG_COLLECTION : multi);
  const minTypes = onlyMulti ? 2 : 1;

  const q = useQuery(
    `genes|${ds}|${ver}|${model.coll}|${selected.join("\u0001")}|${JSON.stringify(apiFilters)}|${minTypes}`,
    (signal) => api.analysisGenes(ds, { ...analysisBody(model.coll, selected, apiFilters), min_cell_types: minTypes }, { signal }),
    { scope: `${ds}|${ver}|${model.coll}|${selected.join("\u0001")}` }
  );
  const genes = q.data ? q.data.genes : null;

  const { list, shown } = useMemo(() => {
    if (!genes) return { list: [], shown: [] };
    const s = search.trim().toUpperCase();
    const l = genes.filter((r) => !s || r.gene.toUpperCase().includes(s)).sort((a, b) => b.cell_type_count - a.cell_type_count || b.pathway_count - a.pathway_count || a.gene.localeCompare(b.gene));
    if (sort)
      l.sort((a, b) => {
        const va = a[sort.k];
        const vb = b[sort.k];
        const c = typeof va === "string" ? va.localeCompare(vb) : va - vb;
        return c * sort.dir || b.cell_type_count - a.cell_type_count || a.gene.localeCompare(b.gene);
      });
    return { list: l, shown: allGenes ? l : l.slice(0, GENE_LIMIT) };
  }, [genes, search, sort, allGenes]);

  // los genes mostrados son la lista de Anterior / Siguiente de la ficha de gen
  const key = shown.map((r) => r.gene).join(",");
  useEffect(() => {
    setGeneCtx({ list: shown.map((r) => r.gene), label: "la lista de genes" });
    return () => setGeneCtx({ list: [], label: "" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  const short = (n) => (an.ctByName.get(n) ? an.ctByName.get(n).short : n);
  const th = (k, label, cls) => (
    <th
      className={"sortable " + (cls || "")}
      data-dir={sort && sort.k === k ? (sort.dir > 0 ? "asc" : "desc") : undefined}
      onClick={() => setSort((s) => ({ k, dir: s && s.k === k ? -s.dir : k === "gene" ? 1 : -1 }))}
    >
      {label}
    </th>
  );

  return (
    <section className={"view active" + (q.stale ? " stale" : "")}>
      <div className="card" data-tour="genes">
        <div className="toolbar">
          <h3 style={{ margin: 0 }}>
            Genes recurrentes
            <Help id="genes" />
          </h3>
          <label style={{ fontSize: 13 }} title={canMulti ? "" : "Hace falta más de un tipo celular seleccionado"}>
            <input type="checkbox" checked={onlyMulti} disabled={!canMulti} onChange={(e) => setMulti(e.target.checked)} /> Solo genes en 2 o más tipos
          </label>
          <Help id="genesMulti" />
          <input type="text" className="txt" aria-label="Buscar gen" placeholder="Buscar gen (por ejemplo MX1)" style={{ marginLeft: "auto", minWidth: 240 }} value={search} onChange={(e) => setSearch(e.target.value)} />
          <Help id="genesSearch" />
        </div>
        {onlyMulti && (
          <div className="trunc" role="status">
            <span>
              <b>Lista incompleta a propósito:</b> solo se incluyen los genes que aparecen en 2 o más tipos
              {multi == null && ` (la colección tiene más de ${BIG_COLLECTION} rutas y la lista sería enorme)`}. Los genes de un único tipo no salen.
            </span>
            <button type="button" className="ghost tbtn" onClick={() => setMulti(false)}>
              Incluir genes de un solo tipo
            </button>
          </div>
        )}
        <p className="small">Genes del core_enrichment de las rutas significativas, por número de tipos en que aparecen. Clic en un gen para ver su ficha.</p>
        {!genes ? (
          <QueryNote q={q} what="los genes" />
        ) : (
          <>
            {q.error && <QueryNote q={q} what="los genes" />}
            <div className="scroll">
              <table id="geneTbl">
                <thead>
                  <tr>
                    {th("gene", "Gen", "l")}
                    {th("cell_type_count", "Tipos")}
                    {th("pathway_count", "Rutas")}
                    <th className="l">Detalle</th>
                  </tr>
                </thead>
                <tbody>
                  {!genes.length && (
                    <tr>
                      <td colSpan="4" className="small">
                        {onlyMulti ? "Ningún gen aparece en 2 o más tipos con los filtros actuales." : "No hay genes core en las rutas significativas."}
                      </td>
                    </tr>
                  )}
                  {genes.length > 0 && !shown.length && (
                    <tr>
                      <td colSpan="4" className="small">
                        Ningún gen coincide.
                      </td>
                    </tr>
                  )}
                  {shown.map((r) => (
                    <tr key={r.gene}>
                      <td className="l">
                        <GeneLink g={r.gene} />
                      </td>
                      <td>{r.cell_type_count}</td>
                      <td>{r.pathway_count}</td>
                      <td className="l small">
                        <Detail appearances={r.appearances} short={short} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <ShowAll limit={GENE_LIMIT} total={list.length} what="genes" all={allGenes} onToggle={() => setAllGenes(!allGenes)} />
            <p className="small">{genes.length ? `${list.length} ${list.length === 1 ? "gen" : "genes"}${search.trim() ? " coinciden con la búsqueda" : ""}.` : ""}</p>
          </>
        )}
      </div>
    </section>
  );
}

// Rutas donde aparece un gen, con los tipos y el signo del NES. Las primeras cinco; el resto se despliega.
function Detail({ appearances, short }) {
  const [open, setOpen] = useState(false);
  const grp = [];
  const gi = {};
  appearances.forEach((it) => {
    let k = gi[it.pathway_id];
    if (k == null) {
      k = gi[it.pathway_id] = grp.length;
      grp.push({ id: it.pathway_id, t: [] });
    }
    grp[k].t.push({ ct: it.cell_type, nes: it.nes });
  });
  const list = open ? grp : grp.slice(0, PATHWAY_LIMIT);
  return (
    <>
      {list.map((x, i) => (
        <span key={x.id}>
          {i > 0 && "; "}
          {pretty(x.id)} (
          {x.t.map((t, j) => (
            <span key={j}>
              {j > 0 && ", "}
              {short(t.ct)} <span className={"sg " + (t.nes > 0 ? "up" : "dn")}>{t.nes > 0 ? "+" : "-"}</span>
            </span>
          ))}
          )
        </span>
      ))}
      {grp.length > PATHWAY_LIMIT && (
        <>
          {"; "}
          <button type="button" className="morebtn" onClick={() => setOpen(!open)} title={open ? "Mostrar menos rutas" : "Mostrar las rutas que faltan"}>
            {open ? "mostrar menos" : `+${grp.length - PATHWAY_LIMIT} más`}
          </button>
        </>
      )}
    </>
  );
}
