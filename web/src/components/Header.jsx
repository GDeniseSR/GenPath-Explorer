import { useApp } from "../AppContext.jsx";
import { useOpenSettings } from "./Settings.jsx";
import Help from "./Help.jsx";

const BADGES = {
  demo: ["Datos simulados", "badge sim"],
  upload: ["Datos subidos", "badge up"],
  real: ["Datos reales GSEA", "badge"],
};

export function sourceBadge(dataset) {
  if (!dataset) return ["Sin datos", "badge sim"];
  return BADGES[dataset.source] || BADGES.upload;
}

export default function Header() {
  const { data, theme, setTheme, goBack, goFwd, canBack, canFwd, setPalette, fav, copyLink, openGuide, view, showSide, setShowSide } = useApp();
  const [label, cls] = sourceBadge(data.dataset);
  const openSettings = useOpenSettings();
  return (
    <header>
      <div className="hbar">
        <div className="hnav" data-tour="hnav">
          <button className="hbtn" title="Volver atrás (también Alt + flecha izquierda)" disabled={!canBack} onClick={goBack}>
            Atrás
          </button>
          <button className="hbtn" title="Ir adelante" disabled={!canFwd} onClick={goFwd}>
            Adelante
          </button>
        </div>
        <div className="hutil" data-tour="hutil">
          <button className="hbtn" title="Buscar ruta, gen o tipo (Ctrl+K)" onClick={() => setPalette("search")}>
            Buscar <kbd>Ctrl K</kbd>
          </button>
          <button className="hbtn" title="Ver favoritos" onClick={() => setPalette("fav")}>
            Favoritos <span className="n">({fav.pathways.length + fav.genes.length})</span>
          </button>
          <button className="hbtn" title="Copiar enlace a esta vista" onClick={copyLink}>
            Copiar enlace
          </button>
          <button className="hbtn" title="Imprimir o guardar en PDF" onClick={() => window.print()}>
            Imprimir
          </button>
          <button className="hbtn" title="Modelos de la interpretación y claves de API" onClick={openSettings}>
            Ajustes
          </button>
          <button className={"hbtn" + (view.tab === "guia" ? " cur" : "")} data-tour="guide-btn" title="Guía completa de la aplicación (?)" onClick={() => openGuide()}>
            Guía
          </button>
          <button className="hbtn" title="Mostrar u ocultar la barra de filtros" onClick={() => setShowSide(!showSide)}>
            {showSide ? "Ocultar filtros" : "Mostrar filtros"}
          </button>
          <button className="hbtn" title="Cambiar entre modo claro y oscuro" onClick={() => setTheme(theme === "dark" ? "light" : "dark")}>
            {theme === "dark" ? "Modo claro" : "Modo oscuro"}
          </button>
          <Help id="header" />
        </div>
      </div>
      <div className="htitle">
        <h1>GenPath Explorer</h1>
        <p className="sub">Patrones de rutas entre tipos celulares</p>
        <span className={cls}>{label}</span>
      </div>
    </header>
  );
}
