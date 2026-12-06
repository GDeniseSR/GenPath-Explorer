// Zoom de la interfaz con atajos (Ctrl/Cmd + y -, Ctrl/Cmd 0). Se aplica con la propiedad CSS "zoom"
// del <html>, asi funciona igual en la ventana de la aplicacion que en el navegador y no depende
// de los atajos nativos del sistema (que no existen en todas las ventanas).
//
// Con zoom, las unidades vh/vw y las coordenadas de getBoundingClientRect dejan de coincidir entre
// navegadores. Por eso el CSS usa --vh y --vw (en px de la pagina ya con zoom), y el codigo que coloca
// ventanas flotantes usa fromViewport()/viewportSize() de aqui.

export const ZOOM_STEPS = [0.7, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2, 2.5];
export const clampZoom = (z) => (typeof z === "number" && isFinite(z) ? Math.min(3, Math.max(0.5, z)) : 1);

let current = 1;
let rectScale = 1; // cuantos px de getBoundingClientRect corresponden a 1 px CSS de la pagina

// Mide como informa este navegador de las posiciones de un elemento con zoom.
function calibrate() {
  try {
    const probe = document.createElement("div");
    probe.style.cssText = "position:absolute;left:0;top:0;width:100px;height:1px;visibility:hidden;pointer-events:none;";
    document.body.appendChild(probe);
    const w = probe.getBoundingClientRect().width;
    probe.remove();
    rectScale = w > 0 ? w / 100 : 1;
  } catch (e) {
    rectScale = 1;
  }
}

function updateViewportVars() {
  const root = document.documentElement;
  root.style.setProperty("--zoom", String(current));
  root.style.setProperty("--vh", window.innerHeight / current / 100 + "px");
  root.style.setProperty("--vw", window.innerWidth / current / 100 + "px");
}

export function applyZoom(z) {
  current = clampZoom(z);
  const root = document.documentElement;
  if (current === 1) root.style.removeProperty("zoom");
  else root.style.zoom = String(current);
  calibrate();
  updateViewportVars();
}

export const getZoom = () => current;

// Una medida de getBoundingClientRect -> px CSS de la pagina (lo que usan left/top de los elementos fijos)
export const fromViewport = (v) => v / rectScale;
// Tamano de la ventana en px CSS de la pagina
export const viewportSize = () => ({ w: window.innerWidth / current, h: window.innerHeight / current });

// Rectangulo de un elemento en px CSS de la pagina
export function pageRect(el) {
  const r = el.getBoundingClientRect();
  const f = fromViewport;
  return { left: f(r.left), top: f(r.top), right: f(r.right), bottom: f(r.bottom), width: f(r.width), height: f(r.height) };
}

if (typeof window !== "undefined") {
  window.addEventListener("resize", updateViewportVars);
  updateViewportVars();
}

// Siguiente nivel de zoom (dir = 1 acerca, -1 aleja)
export function stepZoom(dir) {
  const z = current;
  if (dir > 0) return ZOOM_STEPS.find((s) => s > z + 0.001) ?? ZOOM_STEPS[ZOOM_STEPS.length - 1];
  return [...ZOOM_STEPS].reverse().find((s) => s < z - 0.001) ?? ZOOM_STEPS[0];
}
