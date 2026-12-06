import { AppProvider, useApp } from "./AppContext.jsx";
import Header, { sourceBadge } from "./components/Header.jsx";
import Sidebar from "./components/Sidebar.jsx";
import { GeneDrawer, ModalHost, Toast } from "./components/Overlays.jsx";
import Tour from "./components/Tour.jsx";
import Help from "./components/Help.jsx";
import { DEFAULT_FILTERS } from "./lib/filters.js";
import { fmtPadj } from "./lib/format.js";
import { SIGNIFICANCE_LABELS } from "./lib/messages.js";
import { TABS } from "./lib/hash.js";
import Panorama from "./views/Panorama.jsx";
import Comparar from "./views/Comparar.jsx";
import Ruta from "./views/Ruta.jsx";
import Genes from "./views/Genes.jsx";
import Tabla from "./views/Tabla.jsx";
import Datos from "./views/Datos.jsx";
import Interpretacion from "./views/Interpretacion.jsx";
import Guia from "./views/Guia.jsx";

const TAB_LABELS = {
  panorama: "Panorama",
  comparar: "Comparar tipos",
  ruta: "Ruta",
  genes: "Genes",
  tabla: "Tabla",
  datos: "Datos",
  interp: "Interpretación",
};
// La Guía no es una pestaña: se abre desde el botón de la barra superior.
const NAV_TABS = TABS.filter((t) => t !== "guia");
const VIEWS = { panorama: Panorama, comparar: Comparar, ruta: Ruta, genes: Genes, tabla: Tabla, datos: Datos, interp: Interpretacion, guia: Guia };

function FilterChips() {
  const { filters, setFilters, resetFilters, model, hasData } = useApp();
  if (!hasData) return <div className="fchips"></div>;
  const D = DEFAULT_FILTERS;
  const chips = [];
  if (filters.padj !== D.padj) chips.push([filters.padj == null ? "Sin límite de significación" : "signif. ≤ " + fmtPadj(filters.padj), { padj: D.padj }]);
  if (filters.nes) chips.push(["|NES| ≥ " + (+filters.nes).toFixed(1), { nes: 0 }]);
  if (filters.dir !== "all") chips.push([filters.dir === "up" ? "Solo enriquecidas" : "Solo suprimidas", { dir: "all" }]);
  if (filters.q) chips.push(["Nombre: " + filters.q, { q: "" }]);
  if (filters.showNS) chips.push(["Con no significativas", { showNS: false }]);
  if (filters.maxRows !== D.maxRows) chips.push(["Mapa: " + filters.maxRows + " rutas", { maxRows: D.maxRows }]);
  const ex = model.cts.filter((c) => filters.excluded.includes(c.name)).map((c) => c.short);
  if (ex.length) chips.push(["Sin: " + ex.join(", "), { excluded: [] }]);
  return (
    <div className="fchips" data-tour="chips">
      <Help id="chips" />
      {chips.length ? (
        <>
          {chips.map(([label, patch]) => (
            <span className="fchip" key={label}>
              {label}
              <button title="Quitar filtro" onClick={() => setFilters(patch)}>
                {"×"}
              </button>
            </span>
          ))}
          <button className="linkbtn" onClick={resetFilters}>
            Restablecer filtros
          </button>
        </>
      ) : (
        <span className="small">Sin filtros adicionales (valores por defecto).</span>
      )}
    </div>
  );
}

// Aviso: los tipos del analisis no usan la misma columna de significacion
function SourceWarning() {
  const { an } = useApp();
  if (!an || !an.mixedSources) return null;
  return (
    <div className="warn">
      Los tipos celulares seleccionados no usan la misma columna de significación:{" "}
      {[...an.bySource].map(([src, names]) => `${SIGNIFICANCE_LABELS[src] || src} (${names.join(", ")})`).join("; ")}. Los filtros y las
      comparaciones mezclan valores que no son equivalentes; interprétalos con cautela.
    </div>
  );
}

function Footer() {
  const { data, model, loadedAt, an } = useApp();
  const b = sourceBadge(data.dataset)[0].toLowerCase();
  return (
    <footer>
      <p>
        {b.charAt(0).toUpperCase() + b.slice(1)}: {data.files.length} {data.files.length === 1 ? "archivo" : "archivos"}, colección {model.coll || "sin definir"},{" "}
        {model.cts.length} {model.cts.length === 1 ? "tipo celular" : "tipos celulares"}{an ? ` y ${an.pathwayIds.length} ${an.pathwayIds.length === 1 ? "ruta" : "rutas"} con los filtros actuales` : ""}. Cargado el {loadedAt.toLocaleString("es-ES")}.
      </p>
    </footer>
  );
}

function Shell() {
  const { view, goTab, showSide, data } = useApp();
  const View = VIEWS[view.tab] || Panorama;
  const isGuide = view.tab === "guia";
  const sideVisible = showSide && !isGuide; // la guia ocupa todo el ancho

  if (data.error && !data.dataset && data.ready) {
    return (
      <>
        <Header />
        <div className="fatal">
          <h3 style={{ fontSize: 24, margin: "0 0 8px" }}>No se pudo cargar la aplicación</h3>
          <p>{data.error.message}</p>
          <p className="small">Comprueba que el servidor está en marcha (http://127.0.0.1:28473) y vuelve a intentarlo.</p>
          <button className="primary" onClick={data.retry}>
            Reintentar
          </button>
        </div>
      </>
    );
  }

  return (
    <>
      {data.loading && <div className="loadbar"></div>}
      <Header />
      <div className={"layout" + (sideVisible ? "" : " nofilters")}>
        {sideVisible && <Sidebar />}
        <main>
          {data.error && (
            <div className="errbox">
              {data.error.message} <button className="linkbtn" onClick={data.retry}>Reintentar</button>
            </div>
          )}
          {!isGuide && <FilterChips />}
          {!isGuide && <SourceWarning />}
          <nav className="tabs" role="tablist" aria-label="Secciones" data-tour="tabs">
            {NAV_TABS.map((t, i) => (
              <button key={t} role="tab" aria-selected={view.tab === t} title={"Atajo: tecla " + (i + 1)} className={"tab" + (view.tab === t ? " active" : "")} onClick={() => goTab(t)}>
                {TAB_LABELS[t]}
                <sup>{i + 1}</sup>
              </button>
            ))}
            <span className="tabhelp">
              <Help id="tabs" />
            </span>
          </nav>
          <View />
        </main>
      </div>
      <Footer />
      <GeneDrawer />
      <ModalHost />
      <Tour />
      <Toast />
    </>
  );
}

export default function App() {
  return (
    <AppProvider>
      <Shell />
    </AppProvider>
  );
}
