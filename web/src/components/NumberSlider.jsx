import { useEffect, useState } from "react";
import Help from "./Help.jsx";

// Campo numerico con deslizable y caja de texto sincronizados.
// Se puede mover el deslizable o escribir el valor con el teclado:
//   - al escribir un valor valido se aplica al momento
//   - Flecha arriba / abajo suben o bajan un paso (con Mayus, diez pasos)
//   - Intro o al salir del campo: un valor fuera de rango se ajusta al limite mas cercano
//   - se acepta coma o punto decimal y notacion cientifica (1e-3)
const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
const clean = (n) => +n.toFixed(6);

function parse(s) {
  const n = parseFloat(String(s).trim().replace(",", "."));
  return Number.isFinite(n) ? n : null;
}

export default function NumberSlider({ id, label, helpId, value, min, max, step, show, onChange, hint, nullLabel }) {
  const shown = (v) => (v == null ? "" : show ? show(v) : String(v));
  const [txt, setTxt] = useState(shown(value));
  const [focus, setFocus] = useState(false);
  const [msg, setMsg] = useState("");

  // Si el valor cambia desde fuera (deslizable, restablecer filtros, filtro guardado), la caja lo sigue
  useEffect(() => {
    if (!focus) setTxt(shown(value));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value, focus]);

  function typed(e) {
    const s = e.target.value;
    setTxt(s);
    const n = parse(s);
    setMsg("");
    if (n != null && n >= min && n <= max) onChange(clean(n));
  }

  function commit() {
    const n = parse(txt);
    if (n == null) {
      if (txt.trim()) setMsg("Eso no es un número: se mantiene " + shown(value) + ".");
      setTxt(shown(value));
      return;
    }
    const v = clean(clamp(n, min, max));
    if (v !== n) setMsg(`Se ha ajustado a ${shown(v)}, el límite permitido.`);
    else setMsg("");
    setTxt(shown(v));
    if (v !== value) onChange(v);
  }

  function key(e) {
    if (e.key === "Enter") {
      e.preventDefault();
      commit();
    } else if (e.key === "ArrowUp" || e.key === "ArrowDown") {
      e.preventDefault();
      const base = parse(txt) ?? value ?? min;
      const d = (e.key === "ArrowUp" ? 1 : -1) * step * (e.shiftKey ? 10 : 1);
      const v = clean(clamp(base + d, min, max));
      setTxt(shown(v));
      setMsg("");
      onChange(v);
    }
  }

  return (
    <div className="field">
      <label htmlFor={id + "-num"}>
        {label}
        {helpId && <Help id={helpId} />}
      </label>
      <div className="numrow">
        <input
          type="range"
          id={id}
          aria-label={label}
          min={min}
          max={max}
          step={step}
          value={value ?? max}
          onChange={(e) => {
            setMsg("");
            onChange(clean(+e.target.value));
          }}
        />
        <input
          type="text"
          inputMode="decimal"
          id={id + "-num"}
          className="numin"
          autoComplete="off"
          spellCheck="false"
          placeholder={value == null ? nullLabel || "" : ""}
          value={txt}
          onChange={typed}
          onFocus={(e) => {
            setFocus(true);
            e.target.select();
          }}
          onBlur={() => {
            setFocus(false);
            commit();
          }}
          onKeyDown={key}
        />
      </div>
      {msg && (
        <div className="hint warnhint" role="status">
          {msg}
        </div>
      )}
      {hint && <div className="hint">{hint}</div>}
    </div>
  );
}
