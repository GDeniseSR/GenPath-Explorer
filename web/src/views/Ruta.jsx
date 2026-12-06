import { useEffect, useState } from "react";
import { api } from "../api/client.js";
import { useApp } from "../AppContext.jsx";
import { AnalysisGate, CardTools, DataTable, DirTag, GeneChips, GeneLink, QueryNote, TypePill } from "../components/common.jsx";
import { PathwayBars } from "../components/charts.jsx";
import Help from "../components/Help.jsx";
import { useQuery } from "../hooks/useQuery.js";
import { analysisBody } from "../lib/filters.js";
import { fmtP, fmtS, num, pct, pretty } from "../lib/format.js";
import { SIGNIFICANCE_LABELS } from "../lib/messages.js";
import { METRICS } from "../lib/metrics.js";

export default function Ruta() {
  return (
    <AnalysisGate>
      <Content />
    </AnalysisGate>
  );
}

function Content() {
  const { model, selected, an, ds, ver, apiFilters, view, go, fav, toggleFav, setGeneCtx } = useApp();
  const [onlyShared, setOnlyShared] = useState(true);
  const id = view.pw;

  // POST /analysis/pathway: patron, filas con genes y solapamiento (el filtro por nombre no cuenta)
  const q = useQuery(
    id ? `pathway|${ds}|${ver}|${model.coll}|${selected.join("\u0001")}|${JSON.stringify(apiFilters)}|${id}` : null,
    (signal) => api.analysisPathway(ds, { ...analysisBody(model.coll, selected, apiFilters), pathway_id: id }, { signal }),
    { scope: `${ds}|${ver}|${model.coll}|${id}` }
  );
  const d = q.data;

  // genes de la ruta (de todos los tipos), para Anterior / Siguiente en la ficha de gen
  const geneList = d ? [...new Set(d.cell_types.flatMap((c) => (c.row ? c.row.genes : [])))].sort() : null;
  const geneKey = geneList ? geneList.join(",") : "";
  useEffect(() => {
    if (geneList) setGeneCtx({ list: geneList, label: "esta ruta" });
    return () => setGeneCtx({ list: [], label: "" });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [geneKey]);

  const options = an.pathwayIds.includes(id) || !id ? an.pathwayIds : [id, ...an.pathwayIds];
  const header = (
    <div className="toolbar">
      <h3 style={{ margin: 0 }}>
        Detalle de ruta
        <Help id="ruta" />
      </h3>
      <select className="txt" title="Elige una ruta" style={{ marginLeft: "auto", minWidth: 300, maxWidth: "100%" }} value={id} onChange={(e) => go({ pw: e.target.value })}>
        {options.map((x) => (
          <option key={x} value={x}>
            {pretty(x)}
          </option>
        ))}
      </select>
    </div>
  );

  if (!id)
    return (
      <section className="view active">
        <div className="card">
          {header}
          <p className="small">No hay rutas cargadas.</p>
        </div>
      </section>
    );

  if (q.error)
    return (
      <section className="view active">
        <div className="card">
          {header}
          <div className={q.error.status === 404 ? "info" : "errbox"} style={{ marginTop: 10 }}>
            {q.error.message}{" "}
            {q.error.status === 404 ? (
              an.pathwayIds.length > 0 && (
                <button className="linkbtn" onClick={() => go({ pw: (an.patterns[0] && an.patterns[0].pathway_id) || an.pathwayIds[0] })}>
                  Elegir otra ruta
                </button>
              )
            ) : (
              <button className="linkbtn" onClick={q.retry}>
                Reintentar
              </button>
            )}
          </div>
        </div>
      </section>
    );

  if (!d)
    return (
      <section className="view active">
        <div className="card">
          {header}
          <QueryNote q={q} what="la ruta" />
        </div>
      </section>
    );

  const entries = d.cell_types.map((c) => {
    const ct = an.ctByName.get(c.cell_type);
    return { name: c.cell_type, short: ct ? ct.short : c.cell_type, source: ct ? ct.source : null, row: c.row };
  });
  const okList = entries.filter((e) => e.row && e.row.significant);
  const t = d.pattern;
  const isFav = fav.pathways.includes(id);
  const withRow = entries.filter((e) => e.row);

  return (
    <section className={"view active" + (q.stale ? " stale" : "")}>
      <div className="card" data-tour="pathway">
        {header}
        <div>
          <div style={{ margin: "8px 0" }}>
            <button className={"ghost star" + (isFav ? " on" : "")} onClick={() => toggleFav("pathways", id)}>
              {isFav ? "En favoritos" : "Guardar en favoritos"}
            </button>
          </div>
          <b className="pwtitle">{pretty(id)}</b> {t ? <TypePill t={t} /> : <span className="pill n">no cumple los filtros</span>}
          <p className="small" style={{ margin: "6px 0 0" }}>
            {okList.length ? (
              <>
                {okList.map((e, i) => (
                  <span key={e.name}>
                    {i > 0 && "; "}
                    {e.short} {fmtS(e.row.nes, 2)} (<DirTag nes={e.row.nes} />)
                  </span>
                ))}
                .
              </>
            ) : (
              "En los tipos seleccionados esta ruta no es significativa con los filtros actuales."
            )}
          </p>
        </div>
      </div>

      <div className="grid2">
        <div className="card">
          <h3>
            NES en cada tipo celular
            <Help id="pwBars" />
          </h3>
          <div id="pwBars">
            <PathwayBars entries={entries} />
          </div>
          <p className="small">Barras claras: la ruta está en la tabla pero no cumple los filtros.</p>
          <CardTools chartId="pwBars" help={["NES por tipo", "NES de la ruta elegida en cada tipo celular. La opacidad baja indica que no es significativa con los filtros."]} />
        </div>
        <div className="card">
          <h3>
            Estadísticas por tipo
            <Help id="pwStats" />
          </h3>
          {withRow.length ? (
            <>
              <DataTable
                columns={[
                  {
                    label: "Tipo",
                    cls: "l",
                    val: (e) => e.short,
                    render: (e) => (
                      <>
                        <b>{e.short}</b>
                        {e.row.significant ? "" : <> <span className="pill n">fuera de filtros</span></>}
                      </>
                    ),
                  },
                  { label: "NES", val: (e) => e.row.nes, render: (e) => fmtS(e.row.nes, 2) },
                  {
                    label: "Significación",
                    val: (e) => e.row.significance,
                    render: (e) => (
                      <>
                        {fmtP(e.row.significance)} <span className="small">({SIGNIFICANCE_LABELS[e.source] || "?"})</span>
                      </>
                    ),
                  },
                  { label: "p ajustado", val: (e) => e.row.padj, render: (e) => fmtP(e.row.padj) },
                  { label: "q", val: (e) => e.row.qvalue, render: (e) => fmtP(e.row.qvalue) },
                  { label: "Tamaño", val: (e) => e.row.size, render: (e) => num(e.row.size) },
                  { label: "Genes core", val: (e) => e.row.n_genes, render: (e) => e.row.n_genes },
                ]}
                rows={withRow}
              />
              <p className="small">Valores del archivo. No se recalculan.</p>
            </>
          ) : (
            <p className="small">Esta ruta no está en la tabla de ninguno de los tipos seleccionados.</p>
          )}
        </div>
      </div>
      <div className="card">
        <h3>
          Genes comunes entre tipos
          <Help id="pwGenes" />
        </h3>
        <Overlap d={d} okList={okList} t={t} onlyShared={onlyShared} setOnlyShared={setOnlyShared} />
      </div>
    </section>
  );
}

function Overlap({ d, okList, t, onlyShared, setOnlyShared }) {
  const cg = d.common_genes;
  if (okList.length < 2)
    return (
      <>
        <p className="small">
          {okList.length === 1 ? `La ruta es significativa solo en ${okList[0].name}, así que no hay genes que comparar con otros tipos.` : "No hay tipos con esta ruta significativa."}
        </p>
        {okList.length === 1 && okList[0].row.genes.length > 0 && (
          <>
            <p className="small">Genes del core_enrichment ({okList[0].row.genes.length}):</p>
            <GeneChips genes={okList[0].row.genes.slice().sort()} max={40} />
          </>
        )}
      </>
    );
  if (!cg) return <p className="small">Algún archivo no incluye genes core para esta ruta, así que no se puede calcular el solapamiento.</p>;

  const names = okList.map((e) => e.short);
  const counts = cg.gene_counts;
  const genes = Object.keys(counts).sort((x, y) => counts[y] - counts[x] || x.localeCompare(y));
  const shown = onlyShared ? genes.filter((g) => counts[g] >= 2) : genes;
  const hasSingle = genes.some((g) => counts[g] < 2);
  const sets = okList.map((e) => new Set(e.row.genes));
  const presRows = shown.map((g) => ({ g, has: sets.map((s) => s.has(g)) }));
  const short = (n) => (d.cell_types.length ? okList.find((e) => e.name === n)?.short || n : n);

  return (
    <>
      <div className="info">
        <b>
          {cg.intersection.length} genes comunes a {names.join(", ")}
        </b>
        , de {cg.union_size} genes distintos en total (<b>{pct(cg.pct_union)}</b>).{t === "opposite" || t === "mixed" ? " Ojo: esta ruta cambia en sentido opuesto entre tipos." : ""}
      </div>
      <b>Genes comunes a todos</b>
      <GeneChips genes={cg.intersection} max={60} cls="all" />
      <b style={{ display: "block", marginTop: 12 }}>Solapamiento por parejas</b>
      <DataTable
        columns={[
          { label: "Pareja", cls: "l", val: (r) => r.name, render: (r) => <b>{r.name}</b> },
          { label: "Patrón", cls: "l", val: (r) => (r.same ? "same" : "opposite"), render: (r) => <TypePill t={r.same ? "same" : "opposite"} /> },
          { label: "Genes (A / B)", val: (r) => r.o.n_genes_a, render: (r) => `${r.o.n_genes_a} / ${r.o.n_genes_b}` },
          { label: "Comunes", val: (r) => r.o.intersection.length, render: (r) => <b>{r.o.intersection.length}</b> },
          { label: METRICS.geneOverlap[0].label, val: (r) => r.o.pct_union, render: (r) => pct(r.o.pct_union) },
          { label: METRICS.geneOverlap[1].label, val: (r) => r.o.pct_smaller, render: (r) => pct(r.o.pct_smaller) },
        ]}
        rows={d.pair_overlaps.map((o) => ({ o, same: o.same_direction, name: short(o.cell_type_a) + " y " + short(o.cell_type_b) }))}
      />
      <div className="toolbar" style={{ marginTop: 14 }}>
        <b>Presencia de cada gen por tipo</b>
        <label style={{ marginLeft: "auto", fontSize: 13 }}>
          <input type="checkbox" checked={onlyShared} onChange={(e) => setOnlyShared(e.target.checked)} /> Solo genes presentes en 2 o más tipos
          <Help id="onlyShared" />
        </label>
      </div>
      <div className="scroll">
        <DataTable
          columns={[
            { label: "Gen", cls: "l", val: (r) => r.g, render: (r) => <GeneLink g={r.g} /> },
            ...okList.map((e, k) => ({
              label: e.short,
              cls: "pc",
              val: (r) => (r.has[k] ? 1 : 0),
              render: (r) => <span className={"dot " + (r.has[k] ? (e.row.nes > 0 ? "up" : "down") : "none")} title={r.has[k] ? "en el core_enrichment" : "no está"}></span>,
            })),
            { label: "Tipos", cls: "pc", val: (r) => counts[r.g], render: (r) => `${counts[r.g]} / ${okList.length}` },
          ]}
          rows={presRows}
        />
      </div>
      <p className="small">
        Cuadro rojo: el gen está en el core_enrichment de un tipo donde la ruta está enriquecida. Cuadro azul: suprimida. Cuadro vacío: no está. {shown.length} de {genes.length} genes mostrados.
      </p>
      {onlyShared && hasSingle && (
        <div className="trunc" role="status">
          <span>
            <b>Vista parcial:</b> la tabla solo incluye los genes presentes en 2 o más tipos ({shown.length} de {genes.length}). Faltan {genes.length - shown.length} genes que aparecen en un solo tipo.
          </span>
          <button type="button" className="ghost tbtn" onClick={() => setOnlyShared(false)}>
            Ver todo ({genes.length})
          </button>
        </div>
      )}
      {!onlyShared && hasSingle && (
        <div className="trunc full" role="status">
          <span>Vista completa: se muestran los <b>{genes.length}</b> genes.</span>
          <button type="button" className="ghost tbtn" onClick={() => setOnlyShared(true)}>
            Volver a la vista reducida
          </button>
        </div>
      )}
    </>
  );
}
