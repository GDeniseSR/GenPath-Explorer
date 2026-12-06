import { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useApp } from "../AppContext.jsx";
import { HELP } from "../lib/help.js";
import { helpClosed, helpOpened } from "../lib/helpState.js";
import { pageRect, viewportSize } from "../lib/uiZoom.js";

const W = 330;
const GAP = 8;

// Simbolo "?" pequeno que explica solo el apartado donde esta.
//   id     clave de lib/help.js
export default function Help({ id, inline }) {
  const entry = HELP[id];
  const [open, setOpen] = useState(false);
  const btn = useRef(null);
  const box = useRef(null);
  const [pos, setPos] = useState(null);
  const { openGuide } = useApp();

  const place = useCallback(() => {
    if (!btn.current) return;
    // Todo en px de la pagina (con el zoom de la interfaz ya aplicado)
    const r = pageRect(btn.current);
    const h = box.current ? box.current.offsetHeight : 160;
    const { w: vw, h: vh } = viewportSize();
    let left = Math.min(Math.max(8, r.left + r.width / 2 - W / 2), vw - W - 8);
    let top = r.bottom + GAP;
    if (top + h > vh - 8 && r.top - GAP - h > 8) top = r.top - GAP - h;
    top = Math.max(8, Math.min(top, vh - h - 8));
    setPos({ left, top });
  }, []);

  useLayoutEffect(() => {
    if (open) place();
  }, [open, place]);

  useEffect(() => {
    if (!open) return undefined;
    helpOpened();
    const onKey = (e) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        e.preventDefault();
        setOpen(false);
        btn.current && btn.current.focus();
      }
    };
    const onDown = (e) => {
      if (box.current && box.current.contains(e.target)) return;
      if (btn.current && btn.current.contains(e.target)) return;
      setOpen(false);
    };
    window.addEventListener("keydown", onKey, true);
    document.addEventListener("mousedown", onDown, true);
    window.addEventListener("resize", place);
    window.addEventListener("scroll", place, true);
    return () => {
      helpClosed();
      window.removeEventListener("keydown", onKey, true);
      document.removeEventListener("mousedown", onDown, true);
      window.removeEventListener("resize", place);
      window.removeEventListener("scroll", place, true);
    };
  }, [open, place]);

  if (!entry) return null;
  const [title, body, section] = entry;
  const paras = Array.isArray(body) ? body : [body];

  return (
    <>
      <button
        type="button"
        ref={btn}
        className={"qmark" + (open ? " on" : "") + (inline ? " inl" : "")}
        aria-label={"Ayuda: " + title}
        aria-expanded={open}
        title={"Ayuda: " + title}
        onClick={(e) => {
          e.preventDefault();
          e.stopPropagation();
          setOpen((o) => !o);
        }}
      >
        ?
      </button>
      {open &&
        createPortal(
          <div ref={box} className="helppop" role="dialog" aria-label={title} style={pos ? { left: pos.left, top: pos.top } : { left: 0, top: 0, visibility: "hidden" }}>
            <div className="helphead">
              <b>{title}</b>
              <button type="button" className="helpx" aria-label="Cerrar la ayuda" onClick={() => setOpen(false)}>
                Cerrar
              </button>
            </div>
            {paras.map((p, i) => (
              <p key={i}>{p}</p>
            ))}
            <button
              type="button"
              className="linkbtn"
              onClick={() => {
                setOpen(false);
                openGuide(section || "inicio");
              }}
            >
              Ver en la guía completa
            </button>
          </div>,
          document.body
        )}
    </>
  );
}
