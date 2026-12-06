import { useApp } from "../AppContext.jsx";
import { DNC, UPC, clamp, clip, colorFor, fmtP, fmtS, pretty, stars, teal, txtColor, typeLabel } from "../lib/format.js";
import { SIGNIFICANCE_LABELS } from "../lib/messages.js";

const Hatch = ({ id }) => (
  <defs>
    <pattern id={id} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
      <rect width="6" height="6" fill="#f7fafc" />
      <line x1="0" y1="0" x2="0" y2="6" stroke="#d5dde8" strokeWidth="2" />
    </pattern>
  </defs>
);

const sigName = (source) => SIGNIFICANCE_LABELS[source] || "significación";

// ---------------------------------------------------------------------------
// Mapa de calor: rutas x tipos celulares
// Todo sale de la respuesta de /analysis: filas (con su indicador `significant`),
// patrones y recuentos. Aqui solo se ordena y se agrupa para dibujar.
// ---------------------------------------------------------------------------
export function buildHeatSeq(an, filters, hsort) {
  const order = new Map(an.cts.map((c, i) => [c.name, i]));
  const first = (p) => order.get(p.cell_types[0].cell_type);
  const sorter = {
    nes: (p) => -p.mean_abs_nes,
    sig: (p) => Math.min(...p.cell_types.map((e) => e.significance)),
    ct: (p) => first(p),
  }[hsort];
  const hs = (a) => (sorter ? a.slice().sort((x, y) => sorter(x) - sorter(y)) : a);
  const by = (t) => an.patterns.filter((p) => p.pattern === t);
  const widest = (x, y) => y.cell_types.length - x.cell_types.length || y.mean_abs_nes - x.mean_abs_nes;

  const g1 = hs(by("same").sort(widest));
  const g2 = hs(by("opposite").sort((x, y) => y.mean_abs_nes - x.mean_abs_nes));
  const g3 = hs(by("mixed").sort(widest));
  const g4 = hs(by("specific").sort((x, y) => first(x) - first(y) || Math.abs(y.cell_types[0].nes) - Math.abs(x.cell_types[0].nes)));

  // rutas de la tabla que no son significativas en ningun tipo seleccionado
  const g5 = [];
  if (filters.showNS) {
    an.pathwayIds.forEach((id) => {
      if (an.patById.has(id)) return;
      let best = null;
      an.cts.forEach((c) => {
        const r = c.byId.get(id);
        if (r && (best == null || r.significance < best)) best = r.significance;
      });
      if (best != null) g5.push({ pathway_id: id, best });
    });
    g5.sort((x, y) => x.best - y.best);
  }

  const total = g1.length + g2.length + g3.length + g4.length + g5.length;
  let budget = filters.maxRows;
  const take = (arr) => {
    const t = arr.slice(0, Math.max(0, budget));
    budget -= t.length;
    return t;
  };
  const seq = [];
  const add = (label, full, arr, kind) => {
    if (arr.length) {
      seq.push({ h: label + " (" + full + ")", kind });
      arr.forEach((p) => seq.push({ id: p.pathway_id }));
    }
  };
  add("Mismo sentido en 2 o más tipos", g1.length, take(g1), "same");
  add("Sentido opuesto entre dos tipos", g2.length, take(g2), "opposite");
  add("Mixtas: 3 o más tipos con ambos sentidos", g3.length, take(g3), "mixed");
  add("Específicas de un tipo", g4.length, take(g4), "specific");
  add("No significativas en ningún tipo", g5.length, take(g5), "ns");
  return { seq, total, shown: seq.filter((s) => s.id).length };
}

export function Heatmap({ seq, selectedPw, onOpen }) {
  const { an, dark } = useApp();
  const cols = an.cts;
  const nc = cols.length;
  const W = 700;
  const labelW = 250;
  const rowH = 26;
  const hdrH = 30;
  const top = 52;
  const colW = Math.min(112, (W - labelW - 8) / Math.max(nc, 1));
  let H = top + 6;
  seq.forEach((s) => (H += s.h ? hdrH : rowH));
  const patOf = (id) => (an.patById.has(id) ? typeLabel(an.patById.get(id).pattern) : "no significativa");

  const out = [];
  let y = top;
  seq.forEach((s, k) => {
    if (s.h) {
      out.push(
        <g key={"h" + k}>
          <text className="hm-h" x="0" y={y + 19}>
            {s.h}
          </text>
          <line className="hm-rule" x1="0" x2={W} y1={y + hdrH - 4} y2={y + hdrH - 4} />
        </g>
      );
      y += hdrH;
      return;
    }
    const id = s.id;
    const sel = id === selectedPw;
    const yy = y;
    out.push(
      <g key={id} className="clk" onClick={() => onOpen(id)}>
        <title>{pretty(id)} (clic: abrir en la pestaña Ruta)</title>
        <rect className={"hov row-bg" + (sel ? " sel" : "")} x="0" y={yy} width={labelW - 4} height={rowH - 3} />
        <text x={labelW - 10} y={yy + 17} textAnchor="end" fontSize="12.5" className="lnk-t">
          {clip(pretty(id), 31)}
        </text>
        {cols.map((c, ci) => {
          const r = c.byId.get(id);
          const x = labelW + ci * colW;
          const w = colW - 3;
          const st = sel ? { className: "sel-stroke" } : {};
          const detail = r ? `NES ${fmtS(r.nes, 2)}, ${sigName(c.source)} ${fmtP(r.significance)}, tamaño ${r.size || "-"}, patrón ${patOf(id)}` : "";
          if (r && r.significant)
            return (
              <g key={c.name}>
                <rect x={x} y={yy} width={w} height={rowH - 3} rx="1" fill={colorFor(r.nes, dark)} {...st}>
                  <title>{`${c.name}: ${detail}`}</title>
                </rect>
                <text x={x + w / 2 - 6} y={yy + 17} textAnchor="middle" fontSize="12" fontWeight="700" fill={txtColor(r.nes, dark)} style={{ pointerEvents: "none" }}>
                  {fmtS(r.nes, 2)}
                </text>
                <text x={x + w - 4} y={yy + 11} textAnchor="end" fontSize="10" fill={txtColor(r.nes, dark)} style={{ pointerEvents: "none" }}>
                  {stars(r.significance)}
                </text>
              </g>
            );
          if (r)
            return (
              <g key={c.name}>
                <rect x={x} y={yy} width={w} height={rowH - 3} rx="3" fill={colorFor(r.nes, dark)} fillOpacity="0.35" {...st}>
                  <title>{`${c.name}: ${detail} (no significativa con los filtros)`}</title>
                </rect>
                <text x={x + w / 2} y={yy + 17} textAnchor="middle" fontSize="11.5" className="c-mut" style={{ pointerEvents: "none" }}>
                  {fmtS(r.nes, 2)}
                </text>
              </g>
            );
          return (
            <rect key={c.name} x={x} y={yy} width={w} height={rowH - 3} rx="1" fill="url(#hatch)" {...st}>
              <title>{`${c.name}: la ruta no está en la tabla de este tipo`}</title>
            </rect>
          );
        })}
      </g>
    );
    y += rowH;
  });

  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Mapa de calor de NES por tipo celular">
      <Hatch id="hatch" />
      {cols.map((c, ci) => {
        const cx = labelW + ci * colW + colW / 2;
        const n = c.significantCount;
        return (
          <g key={c.name}>
            <text x={cx} y="20" textAnchor="middle" fontSize="12.5" fontWeight="600">
              {c.short}
            </text>
            <text x={cx} y="35" textAnchor="middle" fontSize="10.5" className="c-mut">
              {n + (n === 1 ? " ruta" : " rutas")}
            </text>
          </g>
        );
      })}
      {out}
    </svg>
  );
}

// ---------------------------------------------------------------------------
// Barras de rutas significativas por tipo
// ---------------------------------------------------------------------------
export function CountBars() {
  const { an, filters } = useApp();
  const W = 420;
  const rowH = 38;
  const H = an.cts.length * rowH + 8;
  const counts = an.cts.map((c) => {
    const sig = c.rows.filter((r) => r.significant);
    return { c, up: sig.filter((r) => r.nes > 0).length, down: sig.filter((r) => r.nes < 0).length };
  });
  const mx = Math.max(1, ...counts.map((x) => x.up + x.down));
  const labelW = 100;
  const sc = (W - labelW - 20) / mx;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Rutas significativas por tipo">
      {counts.map(({ c, up, down }, i) => {
        const y = 4 + i * rowH;
        const label = (
          <text x={labelW - 8} y={y + 20} textAnchor="end" fontSize="12" fontWeight="600">
            {c.short}
          </text>
        );
        if (up + down === 0)
          return (
            <g key={c.name}>
              {label}
              <text x={labelW} y={y + 20} fontSize="12" className="c-mut">
                {c.rows.length ? "0 significativas" : filters.q ? "ninguna ruta con ese nombre" : "sin filas en el archivo"}
              </text>
            </g>
          );
        return (
          <g key={c.name}>
            {label}
            {up > 0 && (
              <>
                <rect x={labelW} y={y + 6} width={up * sc} height="22" fill={UPC} />
                <text x={labelW + (up * sc) / 2} y={y + 22} textAnchor="middle" fontSize="12" fontWeight="700" fill="#fff">
                  {up}
                </text>
              </>
            )}
            {down > 0 && (
              <>
                <rect x={labelW + up * sc} y={y + 6} width={down * sc} height="22" fill={DNC} />
                <text x={labelW + up * sc + (down * sc) / 2} y={y + 22} textAnchor="middle" fontSize="12" fontWeight="700" fill="#fff">
                  {down}
                </text>
              </>
            )}
          </g>
        );
      })}
    </svg>
  );
}

// ---------------------------------------------------------------------------
// Matriz de similitud entre tipos (jaccard_signed u overlap_signed del backend)
// ---------------------------------------------------------------------------
export function SimMatrix() {
  const { an, pair, go, dark, simMetric } = useApp();
  const cts = an.cts;
  const n = cts.length;
  const cell = 78;
  const labelW = 110;
  const top = 36;
  const W = labelW + n * cell + 4;
  const H = top + n * 40 + 4;
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Matriz de similitud entre tipos celulares">
      <Hatch id="hatch2" />
      {cts.map((c, j) => (
        <text key={c.name} x={labelW + j * cell + cell / 2} y="22" textAnchor="middle" fontSize="12" fontWeight="700">
          {c.short}
        </text>
      ))}
      {cts.map((ci, i) => {
        const y = top + i * 40;
        return (
          <g key={ci.name}>
            <text x={labelW - 8} y={y + 24} textAnchor="end" fontSize="12" fontWeight="700">
              {ci.short}
            </text>
            {cts.map((cj, j) => {
              const x = labelW + j * cell;
              const isSel = (ci.name === pair.a && cj.name === pair.b) || (ci.name === pair.b && cj.name === pair.a);
              if (ci.name === cj.name)
                return (
                  <g key={cj.name}>
                    <rect className="head-fill" x={x} y={y} width={cell - 3} height="37" />
                    <text x={x + cell / 2} y={y + 24} textAnchor="middle" fontSize="12" className="c-mut">
                      {ci.significantCount} rutas
                    </text>
                  </g>
                );
              const sim = an.sim(ci.name, cj.name);
              const v = sim ? sim[simMetric] : null;
              if (v == null)
                return (
                  <g key={cj.name}>
                    <title>No calculable: un tipo no tiene rutas significativas</title>
                    <rect x={x} y={y} width={cell - 3} height="37" fill="url(#hatch2)" />
                    <text x={x + cell / 2} y={y + 24} textAnchor="middle" fontSize="12" className="c-mut">
                      n/c
                    </text>
                  </g>
                );
              return (
                <g key={cj.name} className="clk" onClick={() => go({ a: ci.name, b: cj.name })}>
                  <title>{`${ci.name} y ${cj.name}: ${sim.concordant_count} concordantes, ${sim.opposite_count} opuestas`}</title>
                  <rect className={"hov" + (isSel ? " sel-stroke" : "")} x={x} y={y} width={cell - 3} height="37" fill={teal(v / 0.5, dark)} />
                  <text x={x + cell / 2} y={y + 24} textAnchor="middle" fontSize="13" fontWeight="700" fill={v / 0.5 > 0.55 ? "#fff" : undefined} style={{ pointerEvents: "none" }}>
                    {v.toFixed(2)}
                  </text>
                </g>
              );
            })}
          </g>
        );
      })}
    </svg>
  );
}

// ---------------------------------------------------------------------------
// NES de A y de B en las rutas compartidas. items: [{ id, nesA, nesB }]
// ---------------------------------------------------------------------------
export function Dumbbell({ items, A, B, onOpen }) {
  const W = 700;
  const labelW = 250;
  const rowH = 30;
  const top = 34;
  const plotW = W - labelW - 24;
  const sc = plotW / 6;
  const cx = labelW + plotW / 2;
  const H = top + items.length * rowH + 26;
  const ticks = [-3, -2, -1, 0, 1, 2, 3];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="NES de A y B en las rutas compartidas">
      <circle cx={labelW} cy="14" r="6" fill="#0072B2" />
      <text x={labelW + 10} y="18" fontSize="12">
        {A}
      </text>
      <circle cx={labelW + 110} cy="14" r="6" fill="#E69F00" />
      <text x={labelW + 120} y="18" fontSize="12">
        {B}
      </text>
      {ticks.map((t) => {
        const x = cx + t * sc;
        return (
          <g key={t}>
            <line className={t === 0 ? "zero-line" : "grid-line"} x1={x} x2={x} y1={top} y2={top + items.length * rowH} />
            <text x={x} y={top + items.length * rowH + 16} textAnchor="middle" fontSize="11" className="c-mut">
              {t}
            </text>
          </g>
        );
      })}
      {items.map((it, i) => {
        const y = top + i * rowH + 14;
        const xa = cx + clamp(it.nesA, -3, 3) * sc;
        const xb = cx + clamp(it.nesB, -3, 3) * sc;
        const opp = it.nesA > 0 !== it.nesB > 0;
        return (
          <g key={it.id} className="clk" onClick={() => onOpen(it.id)}>
            <title>{`Clic: abrir en la pestaña Ruta. ${pretty(it.id)}: ${A} ${fmtS(it.nesA, 2)}, ${B} ${fmtS(it.nesB, 2)}`}</title>
            <text x={labelW - 8} y={y + 4} textAnchor="end" fontSize="12.5" className="lnk-t">
              {clip(pretty(it.id), 25)}
              {opp ? " (opuesta)" : ""}
            </text>
            <line className={"conn" + (opp ? " opp" : "")} x1={xa} x2={xb} y1={y} y2={y} />
            <circle cx={xa} cy={y} r="7" fill="#0072B2" />
            <circle cx={xb} cy={y} r="7" fill="#E69F00" />
          </g>
        );
      })}
    </svg>
  );
}

// ---------------------------------------------------------------------------
// NES de una ruta en cada tipo. entries: [{ short, row }] (row null: no esta en la tabla)
// ---------------------------------------------------------------------------
export function PathwayBars({ entries }) {
  const W = 480;
  const H = 250;
  const m = { l: 36, r: 10, t: 16, b: 44 };
  const zero = m.t + (H - m.t - m.b) / 2;
  const half = (H - m.t - m.b) / 2;
  const sc = half / 3;
  const slot = (W - m.l - m.r) / Math.max(entries.length, 1);
  const bw = Math.min(56, slot - 14);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="NES de la ruta en cada tipo celular">
      {[-3, -2, -1, 0, 1, 2, 3].map((v) => {
        const y = zero - v * sc;
        return (
          <g key={v}>
            <line className={v === 0 ? "zero-line" : "grid-line"} x1={m.l} x2={W - m.r} y1={y} y2={y} />
            <text x={m.l - 6} y={y + 4} textAnchor="end" fontSize="11" className="c-mut">
              {v}
            </text>
          </g>
        );
      })}
      {entries.map((e, i) => {
        const cx = m.l + slot * i + slot / 2;
        const label = (
          <text x={cx} y={H - 22} textAnchor="middle" fontSize="11.5" fontWeight="600">
            {e.short}
          </text>
        );
        if (!e.row)
          return (
            <g key={e.name}>
              {label}
              <text x={cx} y={zero - 6} textAnchor="middle" fontSize="11" className="c-mut">
                no está
              </text>
            </g>
          );
        const v = e.row.nes;
        const h = Math.abs(v) * sc;
        const y = v >= 0 ? zero - h : zero;
        return (
          <g key={e.name}>
            {label}
            <rect x={cx - bw / 2} y={y.toFixed(1)} width={bw} height={h.toFixed(1)} fill={v >= 0 ? UPC : DNC} {...(e.row.significant ? {} : { fillOpacity: "0.3" })} />
            <text x={cx} y={(v >= 0 ? y - 4 : y + h + 13).toFixed(1)} textAnchor="middle" fontSize="12" fontWeight="700">
              {fmtS(v, 2)}
            </text>
            <text x={cx} y={H - 8} textAnchor="middle" fontSize="10.5" className="c-mut">
              {stars(e.row.significance)}
            </text>
          </g>
        );
      })}
    </svg>
  );
}
