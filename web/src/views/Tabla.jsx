import { useMemo, useState } from "react";
import { useApp } from "../AppContext.jsx";
import { AnalysisGate, NsPill, TypePill } from "../components/common.jsx";
import Help from "../components/Help.jsx";
import ShowAll from "../components/ShowAll.jsx";
import { fmtP, fmtS, num, pretty, saveText, typeLabel } from "../lib/format.js";

const ROW_LIMIT = 300;

const COLS = [
  { k: "ct", label: "Tipo celular", cls: "l" },
  { k: "name", label: "Ruta", cls: "l" },
  { k: "nes", label: "NES" },
  { k: "padj", label: "p ajustado" },
  { k: "q", label: "q" },
  { k: "size", label: "Tamaño" },
  { k: "ncore", label: "Genes core" },
  { k: "type", label: "Patrón", cls: "l" },
];

// Filas de la tabla: salen de /analysis. El patron de cada ruta viene del backend.
function flatRows(an, includeNS) {
  const out = [];
  an.cts.forEach((c) => {
    c.rows.forEach((r) => {
      if (!r.significant && !includeNS) return;
      const p = an.patById.get(r.pathway_id);
      out.push({
        ct: c.short,
        id: r.pathway_id,
        name: pretty(r.pathway_id),
        nes: r.nes,
        sig: r.significance,
        padj: r.padj,
        q: r.qvalue,
        size: r.size,
        ncore: r.n_genes,
        type: r.significant && p ? p.pattern : "ns",
        sign: r.nes > 0 ? "enriquecida" : "suprimida",
      });
    });
  });
  return out;
}

// Orden: los valores vacios (null) van siempre al final. Sin orden elegido: por significacion.
const sortKey = (r, k) => (k === "default" ? r.sig : r[k]);
function compare(a, b, sort) {
  const k = sort ? sort.k : "default";
  const dir = sort ? sort.dir : 1;
  const va = sortKey(a, k);
  const vb = sortKey(b, k);
  if (va == null || vb == null) return va == null && vb == null ? 0 : va == null ? 1 : -1;
  return dir * (typeof va === "string" ? va.localeCompare(vb) : va - vb);
}

export default function Tabla() {
  return (
    <AnalysisGate>
      <Content />
    </AnalysisGate>
  );
}

function Content() {
  const { an, view, openPathway, prefs, savePrefs } = useApp();
  const [tblAll, setTblAll] = useState(false);
  const [allRows, setAllRows] = useState(false); // Ver todo: sin el limite de filas
  const [sort, setSort] = useState(null);
  const [menu, setMenu] = useState(false);
  const hide = prefs.hidden_columns; // claves de columna
  const pin = prefs.pin_first_column;

  const all = useMemo(() => flatRows(an, tblAll), [an, tblAll]);
  const list = useMemo(() => all.slice().sort((a, b) => compare(a, b, sort)), [all, sort]);
  const shown = allRows ? list : list.slice(0, ROW_LIMIT);
  const vis = COLS.filter((c) => !hide.includes(c.k));

  function toggleCol(k, on) {
    savePrefs({ hidden_columns: on ? hide.filter((x) => x !== k) : [...hide, k] });
  }
  function csv() {
    const esc = (x) => (/[",\n]/.test(String(x)) ? '"' + String(x).replace(/"/g, '""') + '"' : x);
    const out = ["tipo_celular,ruta,sentido,NES,p_ajustado,q,tamano,genes_core,patron"];
    const exp = (x) => (x == null ? "" : x.toExponential(3));
    list.forEach((r) =>
      out.push(
        [r.ct, r.id, r.sign, r.nes.toFixed(4), exp(r.padj), exp(r.q), r.size ?? "", r.ncore, r.type === "ns" ? "no significativa" : typeLabel(r.type)].map(esc).join(",")
      )
    );
    saveText(out.join("\n"), "text/csv", "gsea_resultados.csv");
  }

  const cell = (r, c) => {
    switch (c.k) {
      case "ct":
        return <b>{r.ct}</b>;
      case "name":
        return r.name;
      case "nes":
        return (
          <>
            <span className={"sg " + (r.nes > 0 ? "up" : "dn")}>{r.nes > 0 ? "▲" : "▼"}</span> {fmtS(r.nes, 2)}
          </>
        );
      case "padj":
        return fmtP(r.padj);
      case "q":
        return fmtP(r.q);
      case "size":
        return num(r.size);
      case "ncore":
        return r.ncore;
      default:
        return r.type === "ns" ? <NsPill /> : <TypePill t={r.type} />;
    }
  };

  return (
    <section className="view active">
      <div className="card" data-tour="table">
        <div className="toolbar">
          <h3 style={{ margin: 0 }}>
            Resultados
            <Help id="tabla" />
          </h3>
          <label style={{ fontSize: 13 }}>
            <input type="checkbox" checked={tblAll} onChange={(e) => setTblAll(e.target.checked)} /> Incluir filas no significativas
          </label>
          <Help id="tablaNS" />
          <span className="menuwrap" style={{ marginLeft: "auto" }}>
            <button className="ghost" onClick={() => setMenu(!menu)}>
              Columnas
            </button>
            <Help id="tablaCols" />
            {menu && (
              <div className="menu">
                {COLS.map((c) => (
                  <label key={c.k}>
                    <input type="checkbox" checked={!hide.includes(c.k)} onChange={(e) => toggleCol(c.k, e.target.checked)} /> {c.label}
                  </label>
                ))}
                <label style={{ borderTop: "1px solid var(--line)", marginTop: 4, paddingTop: 6 }}>
                  <input
                    type="checkbox"
                    checked={pin}
                    onChange={(e) => savePrefs({ pin_first_column: e.target.checked })}
                  />{" "}
                  Fijar primera columna
                </label>
              </div>
            )}
          </span>
          <button className="ghost" onClick={csv}>
            Descargar CSV
          </button>
          <Help id="tablaCsv" />
        </div>
        <div className="scroll" style={{ maxHeight: 560 }}>
          <table id="tbl" className={pin ? "pin" : ""}>
            <thead>
              <tr>
                {vis.map((c) => (
                  <th
                    key={c.k}
                    className={"sortable " + (c.cls || "")}
                    data-dir={sort && sort.k === c.k ? (sort.dir > 0 ? "asc" : "desc") : undefined}
                    onClick={() => setSort((s) => ({ k: c.k, dir: s && s.k === c.k ? -s.dir : 1 }))}
                  >
                    {c.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {shown.length ? (
                shown.map((r, i) => (
                  <tr key={r.ct + r.id + i} className={"rowc" + (r.id === view.pw ? " sel" : "")} title="Clic: abrir esta ruta en la pestaña Ruta" onClick={() => openPathway(r.id)}>
                    {vis.map((c) => (
                      <td key={c.k} className={(c.cls || "") + (c.k === "name" ? " xl" : "")}>
                        {cell(r, c)}
                      </td>
                    ))}
                  </tr>
                ))
              ) : (
                <tr>
                  <td colSpan={vis.length} className="small">
                    Ninguna ruta cumple los filtros.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
        <ShowAll limit={ROW_LIMIT} total={list.length} what="filas" all={allRows} onToggle={() => setAllRows(!allRows)} note="El CSV incluye todas." />
        <p className="small">{list.length} {list.length === 1 ? "fila" : "filas"}.</p>
      </div>
    </section>
  );
}
