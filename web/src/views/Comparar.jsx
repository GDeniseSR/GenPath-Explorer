import { useState } from "react";
import { api } from "../api/client.js";
import { useApp } from "../AppContext.jsx";
import { AnalysisGate, CardTools, DataTable, DirTag, GeneChips, QueryNote, TypePill } from "../components/common.jsx";
import Help from "../components/Help.jsx";
import ShowAll, { take } from "../components/ShowAll.jsx";
import { Dumbbell, SimMatrix } from "../components/charts.jsx";
import { useQuery } from "../hooks/useQuery.js";
import { pairBody } from "../lib/filters.js";
import { fmtP, fmtS, pct, pretty } from "../lib/format.js";
import { METRICS, getSimMetric } from "../lib/metrics.js";
import { SIGNIFICANCE_LABELS } from "../lib/messages.js";
import { rowOf } from "../lib/shape.js";

export default function Comparar() {
  return (
    <AnalysisGate minTypes={2}>
      <Content />
    </AnalysisGate>
  );
}

function Content() {
  const { selected, pair, setPair, simMetric, setSimMetric, openPathway, an } = useApp();
  const metric = getSimMetric(simMetric);
  const opts = selected.map((n) => (
    <option key={n} value={n}>
      {n}
    </option>
  ));
  return (
    <section className="view active">
      <div className="grid2w">
        <div className="card" data-tour="sim">
          <div className="toolbar">
            <h3 style={{ margin: 0 }}>
              Similitud entre tipos
              <Help id="sim" />
            </h3>
            <select className="mini" style={{ marginLeft: "auto" }} value={simMetric} onChange={(e) => setSimMetric(e.target.value)}>
              {METRICS.similarity.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.label}
                </option>
              ))}
            </select>
            <Help id="simMetric" />
          </div>
          <div id="sim">
            <SimMatrix />
          </div>
          <p className="small">
            {metric.label}: {metric.desc} La diagonal es el número de rutas significativas de cada tipo. Clic en una celda para ver la pareja.
          </p>
          <CardTools chartId="sim" help={["Similitud entre tipos", "Cuánto se parecen dos tipos en sus rutas significativas según la métrica elegida. Clic en una celda para compararlos."]} />
        </div>
        <div className="card">
          <h3>
            Pareja a comparar
            <Help id="pair" />
          </h3>
          <div className="field">
            <label htmlFor="selA">Tipo A</label>
            <select id="selA" value={pair.a ?? ""} onChange={(e) => setPair("a", e.target.value)}>
              {opts}
            </select>
          </div>
          <div className="field">
            <label htmlFor="selB">Tipo B</label>
            <select id="selB" value={pair.b ?? ""} onChange={(e) => setPair("b", e.target.value)}>
              {opts}
            </select>
          </div>
          <PairKpis metric={metric} />
        </div>
      </div>
      {an.mixedSources && pair.a && pair.b && an.ctByName.get(pair.a).source !== an.ctByName.get(pair.b).source && (
        <div className="warn">
          Esta pareja usa columnas de significación distintas: {pair.a} ({SIGNIFICANCE_LABELS[an.ctByName.get(pair.a).source]}) y {pair.b} ({SIGNIFICANCE_LABELS[an.ctByName.get(pair.b).source]}).
        </div>
      )}
      <PairBody onOpen={openPathway} />
    </section>
  );
}

function PairKpis({ metric }) {
  const { an, pair } = useApp();
  const sim = pair.a && pair.b ? an.sim(pair.a, pair.b) : null;
  if (!sim) return <p className="small">Se necesitan al menos 2 tipos celulares distintos.</p>;
  const onlyA = sim.significant_a - sim.concordant_count - sim.opposite_count;
  const onlyB = sim.significant_b - sim.concordant_count - sim.opposite_count;
  const A = an.ctByName.get(pair.a).short;
  const B = an.ctByName.get(pair.b).short;
  const v = sim[metric.id];
  return (
    <>
      <div className="rel">
        <b>{sim.concordant_count}</b> rutas con el mismo sentido
      </div>
      <div className="rel">
        <b>{sim.opposite_count}</b> rutas con sentido opuesto
      </div>
      <div className="rel">
        <b>{onlyA}</b> solo en {A}, <b>{onlyB}</b> solo en {B}
      </div>
      <div className="rel">
        {metric.label}: <b>{v == null ? "no calculable" : v.toFixed(2)}</b>
      </div>
    </>
  );
}

function otherNote(an, ct, id) {
  const r = rowOf(an, ct, id);
  const short = an.ctByName.get(ct).short;
  if (!r) return <span className="small"> (no está en la tabla de {short})</span>;
  return (
    <span className="small">
      {" "}
      (en {short}: NES {fmtS(r.nes, 2)}, {SIGNIFICANCE_LABELS[an.ctByName.get(ct).source]} {fmtP(r.significance)}, fuera de filtros)
    </span>
  );
}

const LIST_LIMIT = 40;

function ListCard({ title, arr, render }) {
  const [all, setAll] = useState(false);
  return (
    <div className="card">
      <h3>
        {title} ({arr.length})
      </h3>
      {arr.length ? (
        <>
          {take(arr, LIST_LIMIT, all).map(render)}
          <ShowAll limit={LIST_LIMIT} total={arr.length} what="rutas" all={all} onToggle={() => setAll(!all)} />
        </>
      ) : (
        <p className="small">Ninguna.</p>
      )}
    </div>
  );
}

const GENE_ROWS_LIMIT = 40;

function PairBody({ onOpen }) {
  const { an, pair, ds, ver, model, apiFilters } = useApp();
  const [allGeneRows, setAllGeneRows] = useState(false);
  const ok = !!(pair.a && pair.b && pair.a !== pair.b);
  const q = useQuery(
    ok ? `pair|${ds}|${ver}|${model.coll}|${pair.a}|${pair.b}|${JSON.stringify(apiFilters)}` : null,
    (signal) => api.analysisPair(ds, pairBody(model.coll, pair.a, pair.b, apiFilters), { signal }),
    { scope: `${ds}|${ver}|${model.coll}|${pair.a}|${pair.b}` }
  );
  if (!ok) return null;
  if (!q.data) return <QueryNote q={q} what="la comparación" />;
  const d = q.data;
  const ctA = an.ctByName.get(pair.a);
  const ctB = an.ctByName.get(pair.b);
  const A = ctA.short;
  const B = ctB.short;
  const conc = d.concordant;
  const opp = d.opposite;
  const items = conc
    .concat(opp)
    .sort((x, y) => Math.abs(y.nes_a) + Math.abs(y.nes_b) - (Math.abs(x.nes_a) + Math.abs(x.nes_b)))
    .map((e) => ({ ...e, id: e.pathway_id, nesA: e.nes_a, nesB: e.nes_b }));
  const oppIds = new Set(opp.map((e) => e.pathway_id));
  const geneRowsAll = items
    .filter((it) => it.gene_overlap.n_genes_a > 0 && it.gene_overlap.n_genes_b > 0)
    .map((it) => ({ it, ov: it.gene_overlap, opp: oppIds.has(it.id) }));
  const geneRows = take(geneRowsAll, GENE_ROWS_LIMIT, allGeneRows);

  const cols = [
    { label: "Ruta", cls: "l", val: (r) => pretty(r.it.id), render: (r) => <b>{pretty(r.it.id)}</b> },
    { label: "Patrón", cls: "l", val: (r) => (r.opp ? "opposite" : "same"), render: (r) => <TypePill t={r.opp ? "opposite" : "same"} /> },
    { label: "Genes " + A, val: (r) => r.ov.n_genes_a, render: (r) => r.ov.n_genes_a },
    { label: "Genes " + B, val: (r) => r.ov.n_genes_b, render: (r) => r.ov.n_genes_b },
    { label: "Comunes", val: (r) => r.ov.intersection.length, render: (r) => <b>{r.ov.intersection.length}</b> },
    { label: METRICS.geneOverlap[0].label, val: (r) => r.ov.pct_union, render: (r) => pct(r.ov.pct_union) },
    { label: METRICS.geneOverlap[1].label, val: (r) => r.ov.pct_smaller, render: (r) => pct(r.ov.pct_smaller) },
    { label: "Genes comunes", cls: "l", val: (r) => r.ov.intersection.length, render: (r) => <GeneChips genes={r.ov.intersection} max={8} /> },
  ];
  const sim = d.similarity;

  return (
    <div className={q.stale ? "stale" : ""}>
      <div className="card">
        <h3>
          Rutas compartidas: NES en A y en B
          <Help id="dumb" />
        </h3>
        <div id="dumb">
          {items.length ? (
            <>
              <Dumbbell items={items} A={A} B={B} onOpen={onOpen} />
              <div className="legend">
                <span>Izquierda de 0: suprimida</span>
                <span>Derecha de 0: enriquecida</span>
                <span>Línea ocre: sentido opuesto</span>
              </div>
              <p className="small">Los nombres largos se abrevian en el gráfico; pasa el ratón por la fila para verlos enteros. Se dibujan las {items.length} rutas compartidas.</p>
            </>
          ) : (
            <p className="small">
              {sim.significant_a === 0 || sim.significant_b === 0
                ? "Uno de los dos tipos no tiene rutas significativas con estos filtros, así que no hay nada que comparar."
                : "Estos dos tipos no comparten ninguna ruta significativa con los filtros actuales."}
            </p>
          )}
        </div>
        {items.length > 0 && <CardTools chartId="dumb" help={["NES en A y en B", "Cada línea une el NES de una ruta compartida en el tipo A y en el tipo B. Si cruzan el cero, el sentido es opuesto."]} />}
      </div>

      <div className="listshelp">
        Listas de la pareja <Help id="pairLists" />
      </div>
      <div className="grid2">
        <ListCard
          title={`Mismo sentido en ${A} y ${B}`}
          arr={conc}
          render={(e) => (
            <div className="rel" key={e.pathway_id}>
              <b>{pretty(e.pathway_id)}</b> <DirTag nes={e.nes_a} /> ({fmtS(e.nes_a, 2)} / {fmtS(e.nes_b, 2)})
            </div>
          )}
        />
        <ListCard
          title="Sentido opuesto"
          arr={opp}
          render={(e) => (
            <div className="rel" key={e.pathway_id}>
              <b>{pretty(e.pathway_id)}</b>: {A} <DirTag nes={e.nes_a} /> ({fmtS(e.nes_a, 2)}), {B} <DirTag nes={e.nes_b} /> ({fmtS(e.nes_b, 2)})
            </div>
          )}
        />
        <ListCard
          title={`Solo en ${A}`}
          arr={d.only_a}
          render={(id) => {
            const r = rowOf(an, pair.a, id);
            return (
              <div className="rel" key={id}>
                <b>{pretty(id)}</b> {r && <><DirTag nes={r.nes} /> ({fmtS(r.nes, 2)})</>}
                {otherNote(an, pair.b, id)}
              </div>
            );
          }}
        />
        <ListCard
          title={`Solo en ${B}`}
          arr={d.only_b}
          render={(id) => {
            const r = rowOf(an, pair.b, id);
            return (
              <div className="rel" key={id}>
                <b>{pretty(id)}</b> {r && <><DirTag nes={r.nes} /> ({fmtS(r.nes, 2)})</>}
                {otherNote(an, pair.a, id)}
              </div>
            );
          }}
        />
      </div>

      <div className="card">
        <h3>
          Genes comunes en las rutas compartidas
          <Help id="pairGenes" />
        </h3>
        {geneRows.length ? (
          <>
            <DataTable columns={cols} rows={geneRows} />
            <ShowAll limit={GENE_ROWS_LIMIT} total={geneRowsAll.length} what="rutas con genes" all={allGeneRows} onToggle={() => setAllGeneRows(!allGeneRows)} />
          </>
        ) : (
          <p className="small">{items.length ? "Los datos no incluyen genes core para estas rutas." : "No hay rutas compartidas."}</p>
        )}
        <p className="small">Genes del core_enrichment. Porcentajes descriptivos, no un test. Clic en un gen para ver su ficha.</p>
      </div>
    </div>
  );
}
