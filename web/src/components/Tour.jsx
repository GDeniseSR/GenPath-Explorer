import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { useApp } from "../AppContext.jsx";
import { pageRect, viewportSize } from "../lib/uiZoom.js";

// ---------------------------------------------------------------------------
// Recorrido interactivo. Sombrea la pantalla y deja a la vista solo la zona de la que habla
// cada paso. Se abre solo la primera vez que se ejecuta la aplicacion y, despues, desde el
// boton "Iniciar el recorrido" de la pestana Guia. Esc lo cierra en cualquier momento.
//   target    selector CSS (o lista de selectores) de la zona que se ilumina; si no existe
//             en ese momento (por ejemplo, no hay datos), el paso se muestra centrado
//   tab       pestana que se abre antes de buscar la zona
// ---------------------------------------------------------------------------
export const TOUR_STEPS = [
  {
    tab: "panorama",
    title: "Bienvenido a GenPath Explorer",
    text: "Esta aplicación compara resultados GSEA entre tipos celulares y te ayuda a ver qué rutas se repiten, cuáles cambian de sentido y qué genes las sostienen. En un minuto te enseño dónde está cada cosa. Pulsa Esc cuando quieras para saltar el recorrido; la guía completa estará siempre en el botón Guía de la parte de arriba.",
  },
  {
    tab: "panorama",
    target: ['[data-tour="ds"]', '[data-tour="coll"]'],
    title: "1. Dataset y colección",
    text: "Todo empieza aquí: el dataset es el conjunto de archivos que analizas y la colección es la familia de rutas (por ejemplo, Hallmark). Los datasets se crean en la pestaña Datos.",
  },
  {
    tab: "panorama",
    target: '[data-tour="celltypes"]',
    title: "2. Tipos celulares",
    text: "Cada casilla es un tipo celular. Desmarca los que no quieras comparar. El número entre paréntesis son las rutas significativas que tiene con los filtros actuales.",
  },
  {
    tab: "panorama",
    target: '[data-tour="thresholds"]',
    title: "3. Significación y NES",
    text: "Puedes mover el deslizable o escribir el número con el teclado en la cajita de al lado. Las flechas arriba y abajo ajustan el valor (con Mayús, más rápido) e Intro lo confirma. Si te pasas del rango permitido, se ajusta al límite.",
  },
  {
    tab: "panorama",
    target: '[data-tour="more-filters"]',
    title: "4. Sentido, nombre y mapa",
    text: "Quédate solo con rutas enriquecidas o suprimidas, busca por parte del nombre de la ruta y decide cuántas rutas dibuja el mapa de calor. Si el mapa se queda corto, un aviso te lo dirá y podrás pulsar Ver todo.",
  },
  {
    tab: "panorama",
    target: '[data-tour="presets"]',
    title: "5. Guardar y comparar filtros",
    text: "Guarda tus combinaciones de filtros con un nombre para reutilizarlas (también puedes renombrarlas). Con «Comparar filtros...» eliges dos cualesquiera de las guardadas y ves qué rutas aparecen solo con una, solo con la otra o con ambas.",
  },
  {
    tab: "panorama",
    target: '[data-tour="chips"]',
    title: "6. Filtros activos",
    text: "Aquí se resume todo lo que has cambiado respecto a los valores por defecto. Pulsa la x de una etiqueta para quitar solo ese filtro, o Restablecer filtros para volver al inicio.",
  },
  {
    tab: "panorama",
    target: '[data-tour="tabs"]',
    title: "7. Las pestañas",
    text: "Panorama (visión general), Comparar tipos (dos a dos), Ruta (una ruta concreta), Genes, Tabla, Datos e Interpretación. También se cambia con las teclas 1 a 7. La Guía no es una pestaña: está siempre en el botón de la parte de arriba.",
  },
  {
    tab: "panorama",
    target: '[data-tour="heat"]',
    title: "8. El mapa de calor",
    text: "Cada fila es una ruta y cada columna un tipo celular. Rojo es enriquecida y azul es suprimida; los asteriscos indican la significación. Haz clic en el nombre de una ruta para abrirla en la pestaña Ruta.",
  },
  {
    tab: "panorama",
    target: ".trunc",
    optional: true,
    title: "9. Avisos de vista parcial",
    text: "Cuando una tabla, lista o gráfico no muestra todo lo que hay (por ejemplo, la tabla de genes se corta en 80 filas), aparece un aviso como este con cuántos elementos se ven de cuántos hay. El botón Ver todo completa la vista y Volver a la vista reducida la deja como estaba.",
  },
  {
    tab: "panorama",
    target: '[data-tour="bars"]',
    title: "10. Rutas por tipo",
    text: "Cuántas rutas enriquecidas (rojo) y suprimidas (azul) tiene cada tipo celular. Debajo verás los cuatro patrones en que se clasifica cada ruta entre tipos.",
  },
  {
    tab: "comparar",
    target: '[data-tour="sim"]',
    title: "11. Comparar tipos",
    text: "La matriz dice cuánto se parecen los tipos entre sí. Haz clic en una celda para ver la pareja con detalle: rutas con el mismo sentido, con sentido opuesto, exclusivas de cada tipo y genes comunes. Necesita 2 o más tipos marcados.",
  },
  {
    tab: "ruta",
    target: '[data-tour="pathway"]',
    title: "12. Una ruta en detalle",
    text: "Elige una ruta con el desplegable (o con las flechas del teclado) para ver su NES en cada tipo, sus estadísticas y qué genes comparten los tipos donde es significativa. Las listas largas de genes se despliegan con el botón +N más.",
  },
  {
    tab: "genes",
    target: '[data-tour="genes"]',
    title: "13. Genes recurrentes",
    text: "Los genes que más se repiten en las rutas significativas. Haz clic en un gen para abrir su ficha con el nombre oficial, alias y todas sus apariciones. Cada detalle recortado se despliega con +N más.",
  },
  {
    tab: "tabla",
    target: '[data-tour="table"]',
    title: "14. Tabla de resultados",
    text: "Todas las filas del análisis, ordenables por cualquier columna. Puedes elegir qué columnas ver, ver las filas que no pasan los filtros y descargar todo en CSV.",
  },
  {
    tab: "datos",
    target: '[data-tour="upload"]',
    title: "15. Cargar tus datos",
    text: "Arrastra aquí tus archivos GSEA (.xlsx, .csv, .tsv o .json). El tipo celular y la colección se deducen del nombre del archivo, y podrás corregirlos en la tabla de archivos que hay debajo.",
  },
  {
    tab: "interp",
    target: '[data-tour="interp"]',
    title: "16. Interpretación",
    text: "Un modelo de lenguaje redacta un resumen de los resultados y un verificador marca en el texto lo que no cuadra con los datos, dentro de cada sección. Los nombres de rutas, genes y tipos son enlaces. Necesita 2 o más tipos y un modelo configurado en Ajustes.",
  },
  {
    tab: "panorama",
    target: '[data-tour="hutil"]',
    title: "17. Barra superior",
    text: "Buscar (Ctrl + K) encuentra rutas, genes y tipos; Favoritos reúne lo que marcaste con la estrella; Copiar enlace guarda la vista exacta; Imprimir saca un PDF limpio; Ajustes configura los modelos de la interpretación.",
  },
  {
    tab: "panorama",
    target: '[data-tour="ds"] .qmark',
    title: "18. El símbolo ?",
    text: "Junto a casi cada apartado, filtro y gráfico hay un pequeño ? como este. Pulsa uno y verás una explicación solo de esa parte, sin salir de donde estás.",
  },
  {
    tab: "panorama",
    target: '[data-tour="guide-btn"]',
    title: "Eso es todo",
    text: "Para una explicación completa de cada función, los atajos de teclado y el significado de cada concepto, pulsa el botón Guía de la parte de arriba cuando quieras. Desde allí también puedes repetir este recorrido. Pulsa Terminar para empezar a explorar.",
  },
];

const PAD = 7;
const GAP = 16;
const MARGIN = 12;

// Rectangulo que cubre todos los elementos del paso (null si no hay ninguno visible)
function measure(target) {
  const sels = [].concat(target || []);
  const els = sels.map((s) => document.querySelector(s)).filter((e) => e && e.getBoundingClientRect().width > 0);
  if (!els.length) return { els: [], rect: null };
  let l = Infinity;
  let t = Infinity;
  let r = -Infinity;
  let b = -Infinity;
  els.forEach((e) => {
    const q = pageRect(e);
    l = Math.min(l, q.left);
    t = Math.min(t, q.top);
    r = Math.max(r, q.right);
    b = Math.max(b, q.bottom);
  });
  return { els, rect: { left: l, top: t, width: r - l, height: b - t } };
}

const sameRect = (a, b) => a && b && ["left", "top", "width", "height"].every((k) => Math.abs(a[k] - b[k]) < 0.5);

// Donde poner la tarjeta: a la derecha de la zona, o a la izquierda, o debajo, o encima
function placeCard(rect, w, h) {
  const { w: vw, h: vh } = viewportSize();
  const clampX = (x) => Math.max(MARGIN, Math.min(x, vw - w - MARGIN));
  const clampY = (y) => Math.max(MARGIN, Math.min(y, vh - h - MARGIN));
  if (!rect) return { left: clampX((vw - w) / 2), top: clampY((vh - h) / 2) };
  const hole = { l: rect.left - PAD, t: rect.top - PAD, r: rect.left + rect.width + PAD, b: rect.top + rect.height + PAD };
  if (hole.r + GAP + w <= vw - MARGIN) return { left: hole.r + GAP, top: clampY(hole.t) };
  if (hole.l - GAP - w >= MARGIN) return { left: hole.l - GAP - w, top: clampY(hole.t) };
  if (hole.b + GAP + h <= vh - MARGIN) return { left: clampX(hole.l), top: hole.b + GAP };
  if (hole.t - GAP - h >= MARGIN) return { left: clampX(hole.l), top: hole.t - GAP - h };
  return { left: clampX(vw - w - 16), top: clampY(vh - h - 16) };
}

export default function Tour() {
  const { tourStep, setTourStep, goTab, view, showSide, setShowSide } = useApp();
  const active = tourStep !== null;
  const step = active ? TOUR_STEPS[Math.min(tourStep, TOUR_STEPS.length - 1)] : null;
  const last = active && tourStep >= TOUR_STEPS.length - 1;

  const viewTab = useRef(view.tab);
  viewTab.current = view.tab;
  const sideRef = useRef(showSide);
  sideRef.current = showSide;

  const [rect, setRect] = useState(null);
  const [ready, setReady] = useState(false); // ya se ha encontrado la zona (o se ha dado por perdida)
  const [pos, setPos] = useState(null);
  const card = useRef(null);
  const primary = useRef(null);

  // Al empezar: se recuerda donde estaba el usuario y se muestran los filtros. Al terminar (por Terminar,
  // por Esc o por lo que sea) se vuelve a esa pestana y se deja la barra lateral como estaba.
  useEffect(() => {
    if (!active) return undefined;
    const startTab = viewTab.current;
    const startSide = sideRef.current;
    setShowSide(true);
    return () => {
      setShowSide(startSide);
      goTab(startTab);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [active]);

  // Cada paso: abrir su pestana, esperar a que exista la zona, llevarla a la vista y seguirla
  useEffect(() => {
    if (!active) return undefined;
    setReady(false);
    setRect(null);
    if (step.tab && viewTab.current !== step.tab) goTab(step.tab);
    let alive = true;
    let raf = 0;
    let scrolled = false;
    const t0 = performance.now();
    const tick = () => {
      if (!alive) return;
      const m = step.target ? measure(step.target) : { els: [], rect: null };
      if (m.rect) {
        if (!scrolled) {
          scrolled = true;
          const vh = viewportSize().h;
          const r = m.rect;
          if (r.top < 70 || r.top + r.height > vh - 20) {
            m.els[0].scrollIntoView({ block: r.height > vh * 0.6 ? "start" : "center", inline: "nearest" });
          }
        }
        setRect((prev) => (sameRect(prev, m.rect) ? prev : m.rect));
        setReady(true);
      } else if (performance.now() - t0 > (step.optional ? 250 : 1600)) {
        setRect(null);
        setReady(true);
      }
      raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => {
      alive = false;
      cancelAnimationFrame(raf);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tourStep, active]);

  useLayoutEffect(() => {
    if (!active || !ready || !card.current) return;
    const w = card.current.offsetWidth;
    const h = card.current.offsetHeight;
    setPos(placeCard(rect, w, h));
  }, [active, ready, rect, tourStep]);

  // Teclado: flechas e Intro; Esc lo gestiona el atajo global (cierra el recorrido)
  const next = () => (last ? setTourStep(null) : setTourStep(tourStep + 1));
  const prev = () => tourStep > 0 && setTourStep(tourStep - 1);
  const keyRef = useRef({});
  keyRef.current = { next, prev };
  useEffect(() => {
    if (!active) return undefined;
    const onKey = (e) => {
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (e.key === "ArrowRight") {
        e.preventDefault();
        keyRef.current.next();
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        keyRef.current.prev();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [active]);

  useEffect(() => {
    if (active && ready && primary.current) primary.current.focus({ preventScroll: true });
  }, [active, ready, tourStep]);

  if (!active) return null;
  const n = TOUR_STEPS.length;
  const hole = rect && { left: rect.left - PAD, top: rect.top - PAD, width: rect.width + PAD * 2, height: rect.height + PAD * 2 };

  return (
    <div className="tour" role="presentation">
      <div className={"tourblock" + (hole ? "" : " dim")} />
      {hole && <div className="tourhole" style={hole} />}
      <div
        ref={card}
        className="tourcard"
        role="dialog"
        aria-modal="true"
        aria-labelledby="tour-title"
        style={ready && pos ? { left: pos.left, top: pos.top } : { left: 0, top: 0, visibility: "hidden" }}
      >
        <div className="tourprog" aria-hidden="true">
          <i style={{ width: ((tourStep + 1) / n) * 100 + "%" }} />
        </div>
        <div className="tourcount">
          Paso {tourStep + 1} de {n}
        </div>
        <h3 id="tour-title">{step.title}</h3>
        <p>{step.text}</p>
        <div className="tourbtns">
          <button type="button" className="linkbtn" onClick={() => setTourStep(null)} title="Saltar el recorrido (Esc)">
            Saltar (Esc)
          </button>
          <span className="grow" />
          {tourStep > 0 && (
            <button type="button" className="ghost" onClick={prev}>
              Atrás
            </button>
          )}
          <button type="button" className="primary" ref={primary} onClick={next}>
            {last ? "Terminar" : "Siguiente"}
          </button>
        </div>
      </div>
    </div>
  );
}
