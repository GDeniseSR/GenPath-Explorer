import { useMemo, useState } from "react";
import { typeLabel, dirWord } from "../lib/format.js";
import { useApp } from "../AppContext.jsx";

export function TypePill({ t }) {
  // t: same | opposite | mixed | specific
  const cls = t === "same" ? "s" : t === "opposite" ? "o" : t === "mixed" ? "m" : "sp";
  return (
    <span className={"pill " + cls}>{typeLabel(t)}</span>
  );
}

export function NsPill() {
  return (
    <span className="pill n">no significativa</span>
  );
}

export function DirTag({ nes }) {
  return (
    <>
      <span className={"sg " + (nes > 0 ? "up" : "dn")}>{nes > 0 ? "▲" : "▼"}</span> {dirWord(nes)}
    </>
  );
}

// Lista de genes: se ven los primeros "max" y el resto se despliega con el boton "+N mas"
export function GeneChips({ genes, max, cls }) {
  const { openGene } = useApp();
  const [open, setOpen] = useState(false);
  if (!genes.length) return <span className="small">Ninguno.</span>;
  return (
    <div className="chips">
      {(open ? genes : genes.slice(0, max)).map((g) => (
        <span key={g} className={"chip gene" + (cls ? " " + cls : "")} title="Clic: ver ficha del gen" onClick={() => openGene(g)}>
          {g}
        </span>
      ))}
      {genes.length > max && (
        <button type="button" className="morebtn" style={{ alignSelf: "center" }} onClick={() => setOpen(!open)} title={open ? "Mostrar solo los primeros genes" : "Mostrar todos los genes de esta lista"}>
          {open ? `mostrar solo ${max}` : `+${genes.length - max} más (ver todos)`}
        </button>
      )}
    </div>
  );
}

export function GeneLink({ g }) {
  const { openGene } = useApp();
  return (
    <span className="glink" title="Clic: ver ficha del gen" onClick={() => openGene(g)}>
      {g}
    </span>
  );
}

const NUMRE = /^[+\-]?\d[\d.,]*(e[+\-]?\d+)?( ?%| ?\/ ?\d+)?$/i;
const isBlank = (v) => v === "" || v == null;

// Tabla con cabeceras ordenables. columns: [{ label, cls, val(row) -> valor de orden, render(row) }]
// Los valores vacios (null) quedan siempre al final, sea cual sea el sentido del orden.
export function DataTable({ id, columns, rows, empty, rowProps }) {
  const [sort, setSort] = useState(null);
  const sorted = useMemo(() => {
    if (!sort) return rows;
    const col = columns[sort.col];
    const vals = rows.map((r) => col.val(r));
    const numeric = vals.some((v) => !isBlank(v)) && vals.every((v) => isBlank(v) || typeof v === "number" || NUMRE.test(String(v)));
    const key = (v) => (numeric ? (typeof v === "number" ? v : parseFloat(String(v).replace(",", "."))) : String(v));
    return rows
      .map((r, i) => ({ r, i, blank: isBlank(vals[i]), v: isBlank(vals[i]) ? null : key(vals[i]) }))
      .sort((a, b) => {
        if (a.blank || b.blank) return a.blank === b.blank ? a.i - b.i : a.blank ? 1 : -1;
        const c = numeric ? (a.v === b.v ? 0 : a.v < b.v ? -1 : 1) : a.v.localeCompare(b.v);
        return c * sort.dir || a.i - b.i;
      })
      .map((x) => x.r);
  }, [rows, sort, columns]);
  return (
    <table id={id}>
      <thead>
        <tr>
          {columns.map((c, i) => (
            <th
              key={i}
              className={"sortable " + (c.cls || "")}
              data-dir={sort && sort.col === i ? (sort.dir > 0 ? "asc" : "desc") : undefined}
              onClick={() => setSort((s) => ({ col: i, dir: s && s.col === i ? -s.dir : 1 }))}
            >
              {c.label}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {sorted.length ? (
          sorted.map((r, i) => (
            <tr key={i} {...(rowProps ? rowProps(r) : {})}>
              {columns.map((c, j) => (
                <td key={j} className={c.cls || ""}>
                  {c.render(r)}
                </td>
              ))}
            </tr>
          ))
        ) : (
          <tr>
            <td colSpan={columns.length} className="small">
              {empty || "Sin datos."}
            </td>
          </tr>
        )}
      </tbody>
    </table>
  );
}

// Botones SVG / PNG / ayuda bajo un grafico
export function CardTools({ chartId, help }) {
  const { openModal, closeModal, toast } = useApp();
  return (
    <div className="cardtools">
      <button title="Descargar como SVG" onClick={() => exportChart(chartId, "svg", toast)}>
        Descargar SVG
      </button>
      <button title="Descargar como PNG" onClick={() => exportChart(chartId, "png", toast)}>
        Descargar PNG
      </button>
      <button
        title="Qué significa este gráfico"
        onClick={() =>
          openModal(
            <>
              <h3>{help[0]}</h3>
              <p>{help[1]}</p>
              <p style={{ textAlign: "right" }}>
                <button className="ghost" onClick={closeModal}>
                  Cerrar
                </button>
              </p>
            </>
          )
        }
      >
        Cómo leerlo
      </button>
    </div>
  );
}

function download(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
}

function exportChart(id, fmt, toast) {
  const host = document.getElementById(id);
  const s = host && host.querySelector("svg");
  if (!s) {
    toast("No hay gráfico que exportar");
    return;
  }
  const c = s.cloneNode(true);
  const a = s.querySelectorAll("*");
  const b = c.querySelectorAll("*");
  for (let i = 0; i < a.length; i++) {
    const tg = a[i].tagName;
    const cs = getComputedStyle(a[i]);
    if (/^(text|rect|circle|path|line|polygon)$/.test(tg)) {
      const f = a[i].getAttribute("fill");
      if (f !== "none" && !(f && f.indexOf("url") === 0)) b[i].setAttribute("fill", cs.fill);
      if (a[i].getAttribute("stroke")) b[i].setAttribute("stroke", cs.stroke);
      if (tg === "text") {
        b[i].setAttribute("font-family", cs.fontFamily);
        b[i].setAttribute("font-style", cs.fontStyle);
        b[i].setAttribute("font-size", cs.fontSize);
      }
    }
  }
  const vb = (s.getAttribute("viewBox") || "0 0 700 400").split(/\s+/).map(Number);
  const W = vb[2];
  const H = vb[3];
  const bg = getComputedStyle(document.documentElement).getPropertyValue("--paper").trim() || "#fff";
  c.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  c.setAttribute("width", W * 2);
  c.setAttribute("height", H * 2);
  c.insertAdjacentHTML("afterbegin", `<rect x="0" y="0" width="${W}" height="${H}" fill="${bg}"/>`);
  const xml = new XMLSerializer().serializeToString(c);
  const name = "genpath_" + id;
  if (fmt === "svg") {
    download(new Blob([xml], { type: "image/svg+xml" }), name + ".svg");
    return;
  }
  const img = new Image();
  img.onload = () => {
    const cv = document.createElement("canvas");
    cv.width = W * 2;
    cv.height = H * 2;
    cv.getContext("2d").drawImage(img, 0, 0);
    cv.toBlob((bl) => download(bl, name + ".png"));
  };
  img.onerror = () => toast("No se pudo crear el PNG; usa SVG");
  img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(xml);
}

export function EmptyData() {
  const { goTab, data } = useApp();
  return (
    <div className="card emptyst">
      <b>{data.loading ? "Cargando datos..." : "No hay datos para analizar."}</b>
      {!data.loading && (
        <>
          <p>
            {data.dataset
              ? "Ningún tipo celular tiene un archivo válido en esta colección. Revisa los archivos en la pestaña Datos."
              : "Carga archivos GSEA o activa un dataset en la pestaña Datos."}
          </p>
          <button className="primary" onClick={() => goTab("datos")}>
            Ir a Datos
          </button>
        </>
      )}
    </div>
  );
}

// Estado de una peticion: cargando o con error (con boton para reintentar)
export function QueryNote({ q, what = "los datos" }) {
  if (q.error)
    return (
      <div className="errbox">
        No se pudieron cargar {what}: {q.error.message}{" "}
        <button className="linkbtn" onClick={q.retry}>
          Reintentar
        </button>
      </div>
    );
  if (q.loading && !q.stale)
    return (
      <div className="card emptyst">
        <b>Cargando {what}...</b>
      </div>
    );
  return null;
}

// Envuelve las vistas que dependen del analisis del backend.
//   minTypes  tipos celulares seleccionados que necesita la vista (2 en Comparar e Interpretación)
export function AnalysisGate({ minTypes = 1, children }) {
  const { hasData, an, aq, selected } = useApp();
  if (!hasData) return <EmptyData />;
  if (selected.length < minTypes)
    return (
      <div className="card emptyst">
        <b>Se necesitan al menos {minTypes} tipos celulares seleccionados.</b>
        <p>
          {selected.length === 1
            ? "Solo hay un tipo celular seleccionado. Marca otro en la barra lateral, o añade más archivos en la pestaña Datos, para poder hacer esta comparación."
            : "Marca más tipos celulares en la barra lateral."}
        </p>
      </div>
    );
  if (!an) return <QueryNote q={aq} what="el análisis" />;
  return (
    <div className={aq.stale ? "stale" : ""}>
      {aq.error && <QueryNote q={aq} what="el análisis" />}
      {children}
    </div>
  );
}
