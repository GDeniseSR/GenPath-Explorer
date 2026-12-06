// Renderizador de markdown sencillo, sin dependencias, pensado para el texto de la interpretacion.
// Soporta titulos, parrafos, negrita, cursiva, codigo, listas (anidadas), citas, tablas, enlaces y lineas.
// Cada trozo de texto conserva su posicion en el texto original, asi se pueden resaltar los
// fragmentos con errores (excerpt) aunque el markdown ya este "dibujado" sin sus asteriscos.

// ---------- Localizar los fragmentos con error en el texto original ----------

// Devuelve los rangos [at, end) de cada fragmento encontrado (sin solapes) y los indices localizados.
// Si dos fragmentos se solapan, solo se resalta el primero (el otro sigue en la lista de errores).
export function locate(text, errors, titleOf) {
  const found = [];
  errors.forEach((e, i) => {
    if (!e.excerpt) return;
    const at = text.indexOf(e.excerpt);
    if (at >= 0) found.push({ at, end: at + e.excerpt.length, i });
  });
  found.sort((a, b) => a.at - b.at || b.end - a.end);
  const ranges = [];
  let pos = 0;
  found.forEach((f) => {
    if (f.at < pos) return;
    ranges.push({ at: f.at, end: f.end, err: errors[f.i], title: titleOf ? titleOf(errors[f.i]) : undefined });
    pos = f.end;
  });
  return { ranges, located: new Set(found.map((f) => f.i)) };
}

// ---------- Entidades: <c>Tipo celular</c>, <g>GEN</g>, <pw id="ID_RUTA">Nombre de la ruta</pw> ----------
// El backend marca asi los tipos celulares (c), genes (g) y rutas (pw) del texto. Se dibujan como
// enlaces (si se pasa "entities" a Markdown) y conservan su posicion en el texto original.
const ENTITY = /^<(pw|g|c)(?:\s+id="([^"]*)")?>([^<>\n]*)<\/\1>/;
const ENTITY_ANY = /<(pw|g|c)(?:\s+id="[^"]*")?>([^<>\n]*)<\/\1>/g;
const ENTITY_STRAY = /<\/?(?:pw|g|c)\b[^<>\n]*>/g;

// El texto sin las etiquetas de entidades (para copiarlo o mostrar un fragmento): <g>STAT3</g> -> STAT3
export function stripEntityTags(text) {
  return String(text == null ? "" : text).replace(ENTITY_ANY, "$2").replace(ENTITY_STRAY, "");
}

// Localiza los errores de una lista de secciones { id, text }. Un error con seccion se busca en su seccion;
// uno general (sin seccion) o cuya seccion no esta, en todas. Devuelve los rangos de cada seccion y
// los errores localizados (el objeto, no el indice).
export function locateInSections(sections, errors, titleOf) {
  const perSection = new Map();
  const located = new Set();
  sections.forEach((s) => {
    const mine = errors.filter((e) => e.section === s.id);
    const loose = errors.filter((e) => !e.section || !sections.some((x) => x.id === e.section));
    const cands = mine.concat(loose.filter((e) => !located.has(e)));
    const r = locate(s.text, cands, titleOf);
    cands.forEach((e, i) => r.located.has(i) && located.add(e));
    perSection.set(s.id, r.ranges);
  });
  return { perSection, located };
}

// ---------- Bloques ----------

const HEAD = /^( {0,3}#{1,6}[ \t]+)(.*?)(?:[ \t]+#+)?[ \t]*$/;
const HR = /^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$/;
const FENCE = /^ {0,3}(```|~~~)/;
const LIST = /^( *)([-*+]|\d{1,9}[.)])([ \t]+)(\S.*)$/;
const QUOTE = /^ {0,3}>[ \t]?/;
const SEP = /^ *\|? *:?-+:?[ \t]*(\| *:?-+:?[ \t]*)*\|? *$/;

const blank = (l) => !l.s.trim();
const indentOf = (s) => s.length - s.trimStart().length;
const isSep = (l) => !!l && l.s.includes("-") && SEP.test(l.s) && (l.s.includes("|") || /^ *:?-+:? *$/.test(l.s));
const isTableStart = (l, next) => l.s.includes("|") && isSep(next);
const startsBlock = (l, next) => HEAD.test(l.s) || HR.test(l.s) || FENCE.test(l.s) || LIST.test(l.s) || QUOTE.test(l.s) || isTableStart(l, next);

function splitLines(text) {
  const out = [];
  let pos = 0;
  for (const part of text.split("\n")) {
    out.push({ s: part.endsWith("\r") ? part.slice(0, -1) : part, o: pos });
    pos += part.length + 1;
  }
  return out;
}

function splitRow(l) {
  const s = l.s;
  const cells = [];
  const push = (a, b) => {
    const t = s.slice(a, b);
    cells.push({ s: t.trim(), o: l.o + a + (t.length - t.trimStart().length) });
  };
  let a = /^\s*\|/.test(s) ? s.indexOf("|") + 1 : 0;
  let end = s.length;
  if (/\|\s*$/.test(s) && !/\\\|\s*$/.test(s)) end = s.lastIndexOf("|");
  if (end < a) end = a;
  let st = a;
  for (let k = a; k < end; k++) {
    if (s[k] === "\\") {
      k++;
      continue;
    }
    if (s[k] === "|") {
      push(st, k);
      st = k + 1;
    }
  }
  push(st, end);
  return cells;
}

function parseBlocks(lines) {
  const out = [];
  let i = 0;
  while (i < lines.length) {
    const l = lines[i];
    if (blank(l)) {
      i++;
      continue;
    }
    let m;

    if ((m = FENCE.exec(l.s))) {
      const fence = m[1];
      const body = [];
      i++;
      while (i < lines.length && !lines[i].s.trim().startsWith(fence)) body.push(lines[i++]);
      i++;
      out.push({ type: "code", lines: body });
      continue;
    }

    if ((m = HEAD.exec(l.s))) {
      out.push({ type: "h", level: m[1].trim().length, lines: [{ s: m[2], o: l.o + m[1].length }] });
      i++;
      continue;
    }

    if (HR.test(l.s)) {
      out.push({ type: "hr" });
      i++;
      continue;
    }

    if (isTableStart(l, lines[i + 1])) {
      const head = splitRow(l);
      const aligns = splitRow(lines[i + 1]).map((c) => (c.s.startsWith(":") && c.s.endsWith(":") ? "center" : c.s.endsWith(":") ? "right" : undefined));
      i += 2;
      const rows = [];
      while (i < lines.length && !blank(lines[i]) && lines[i].s.includes("|")) rows.push(splitRow(lines[i++]));
      out.push({ type: "table", head, aligns, rows });
      continue;
    }

    if (QUOTE.test(l.s)) {
      const inner = [];
      while (i < lines.length && QUOTE.test(lines[i].s)) {
        const len = QUOTE.exec(lines[i].s)[0].length;
        inner.push({ s: lines[i].s.slice(len), o: lines[i].o + len });
        i++;
      }
      out.push({ type: "quote", blocks: parseBlocks(inner) });
      continue;
    }

    if ((m = LIST.exec(l.s))) {
      const ordered = /\d/.test(m[2]);
      const start = ordered ? parseInt(m[2], 10) : 1;
      const base = m[1].length;
      const items = [];
      while (i < lines.length) {
        const mm = LIST.exec(lines[i].s);
        if (!mm || mm[1].length !== base || /\d/.test(mm[2]) !== ordered) break;
        const cIndent = mm[1].length + mm[2].length + mm[3].length;
        const itemLines = [{ s: lines[i].s.slice(cIndent), o: lines[i].o + cIndent }];
        i++;
        while (i < lines.length) {
          const x = lines[i];
          if (blank(x)) {
            let k = i;
            while (k < lines.length && blank(lines[k])) k++;
            if (k < lines.length && indentOf(lines[k].s) > base) {
              while (i < k) itemLines.push({ s: "", o: lines[i++].o });
              continue;
            }
            break;
          }
          const ind = indentOf(x.s);
          if (ind > base) {
            const strip = Math.min(ind, cIndent);
            itemLines.push({ s: x.s.slice(strip), o: x.o + strip });
            i++;
          } else if (!startsBlock(x, lines[i + 1]) && !blank(itemLines[itemLines.length - 1])) {
            itemLines.push({ s: x.s.trimStart(), o: x.o + ind });
            i++;
          } else break;
        }
        items.push(parseBlocks(itemLines));
      }
      out.push({ type: "list", ordered, start, items });
      continue;
    }

    // Parrafo
    const para = [];
    while (i < lines.length && !blank(lines[i]) && (para.length === 0 || !startsBlock(lines[i], lines[i + 1]))) {
      const x = lines[i++];
      const lead = indentOf(x.s);
      para.push({ s: x.s.trim(), o: x.o + lead });
    }
    out.push({ type: "p", lines: para });
  }
  return out;
}

// ---------- Inline ----------

const isAlnum = (c) => !!c && /[\p{L}\p{N}]/u.test(c);
const isSpace = (c) => !c || /\s/.test(c);

function parseInline(s, lo, hi) {
  const nodes = [];
  let ts = lo;
  let i = lo;
  const flush = (end) => {
    if (end > ts) nodes.push({ t: "text", a: ts, b: end });
  };
  while (i < hi) {
    const c = s[i];

    if (c === "\\" && i + 1 < hi && /[\\`*_{}[\]()#+\-.!|>~]/.test(s[i + 1])) {
      flush(i);
      nodes.push({ t: "text", a: i + 1, b: i + 2 });
      i += 2;
      ts = i;
      continue;
    }

    if (c === "`") {
      let n = 1;
      while (s[i + n] === "`") n++;
      const fence = "`".repeat(n);
      const close = s.indexOf(fence, i + n);
      if (close >= 0 && close + n <= hi) {
        flush(i);
        nodes.push({ t: "code", a: i + n, b: close });
        i = close + n;
        ts = i;
      } else i += n;
      continue;
    }

    if (c === "*" || c === "_") {
      let n = 1;
      while (n < 3 && s[i + n] === c) n++;
      // El guion bajo solo abre enfasis al inicio de palabra: asi no rompe HALLMARK_IL6_JAK_STAT3.
      const canOpen = !isSpace(s[i + n]) && (c === "*" || !isAlnum(s[i - 1]));
      if (canOpen) {
        const d = c.repeat(n);
        let from = i + n;
        let close = -1;
        while (from < hi) {
          const j = s.indexOf(d, from);
          if (j < 0 || j + n > hi) break;
          const okSpace = !isSpace(s[j - 1]);
          const okRun = n === 3 || (s[j - 1] !== c && s[j + n] !== c);
          const okWord = c === "*" || !isAlnum(s[j + n]);
          if (j > i + n - 1 && okSpace && okRun && okWord) {
            close = j;
            break;
          }
          from = j + 1;
        }
        if (close > i + n - 1) {
          flush(i);
          const kids = parseInline(s, i + n, close);
          nodes.push(n === 1 ? { t: "em", kids } : n === 2 ? { t: "strong", kids } : { t: "strong", kids: [{ t: "em", kids }] });
          i = close + n;
          ts = i;
          continue;
        }
      }
      i += n;
      continue;
    }

    if (c === "<") {
      const m = ENTITY.exec(s.slice(i, hi));
      if (m) {
        flush(i);
        const open = m[0].indexOf(">") + 1;
        nodes.push({ t: "ent", kind: m[1], id: m[2] || null, a: i + open, b: i + open + m[3].length });
        i += m[0].length;
        ts = i;
        continue;
      }
    }

    if (c === "[") {
      const m = /^\[([^\]]*)\]\(([^)\s]+)(?:\s+"[^"]*")?\)/.exec(s.slice(i, hi));
      if (m) {
        flush(i);
        nodes.push({ t: "link", href: m[2], kids: parseInline(s, i + 1, i + 1 + m[1].length) });
        i += m[0].length;
        ts = i;
        continue;
      }
    }

    i++;
  }
  flush(hi);
  return nodes;
}

// ---------- Dibujo ----------

function withMarks(text, src0, ranges, key) {
  const end = src0 + text.length;
  const out = [];
  let pos = src0;
  for (const r of ranges) {
    if (r.end <= pos) continue;
    if (r.at >= end) break;
    const a = Math.max(r.at, pos);
    const b = Math.min(r.end, end);
    if (a > pos) out.push(text.slice(pos - src0, a - src0));
    out.push(
      <mark key={`${key}m${a}`} className={"hl " + r.err.severity} title={r.title}>
        {text.slice(a - src0, b - src0)}
      </mark>
    );
    pos = b;
  }
  if (pos < end) out.push(text.slice(pos - src0));
  return out;
}

const SAFE_HREF = /^(https?:|mailto:)/i;

const ENTITY_TITLES = {
  pw: (l) => `Abrir la ruta «${l}» en la pestaña Ruta`,
  g: (l) => `Ver la ficha del gen ${l}`,
  c: (l) => `Abrir «${l}» en Comparar tipos`,
};
const ENTITY_CLASS = { pw: "pathway", g: "gene", c: "celltype" };

// entities (opcional): { pw(id, nombre), g(simbolo), c(nombre) }. Con ellas, las entidades son enlaces.
export function Markdown({ text, ranges = [], entities = null }) {
  const blocks = parseBlocks(splitLines(text));

  // Une varias lineas en una cadena y recuerda donde empieza cada una en el texto original.
  const joined = (lines) => {
    const map = [];
    let str = "";
    lines.forEach((l, k) => {
      map.push({ js: str.length, len: l.s.length, o: l.o });
      str += l.s + (k < lines.length - 1 ? "\n" : "");
    });
    return { str, map };
  };

  const leaf = (str, map, a, b, key) => {
    const out = [];
    map.forEach((m, k) => {
      const x = Math.max(a, m.js);
      const y = Math.min(b, m.js + m.len + 1);
      if (y > x) out.push(<span key={key + "." + k} style={{ display: "contents" }}>{withMarks(str.slice(x, y), m.o + (x - m.js), ranges, key + "." + k)}</span>);
    });
    return out;
  };

  const renderNodes = (nodes, str, map, key) =>
    nodes.map((n, k) => {
      const kk = key + "-" + k;
      if (n.t === "text") return leaf(str, map, n.a, n.b, kk);
      if (n.t === "code") return <code key={kk}>{leaf(str, map, n.a, n.b, kk)}</code>;
      if (n.t === "ent") {
        const inner = leaf(str, map, n.a, n.b, kk);
        const label = str.slice(n.a, n.b);
        const handler = entities && entities[n.kind];
        const cls = "ent " + ENTITY_CLASS[n.kind];
        if (!handler) return <span key={kk} className={cls}>{inner}</span>;
        const act = () => {
          // Si se estaba seleccionando texto para copiarlo, no se navega
          const sel = window.getSelection && window.getSelection();
          if (sel && String(sel).length > 0) return;
          handler(n.kind === "pw" ? n.id || label : label, label);
        };
        return (
          <span
            key={kk}
            className={cls + " link"}
            role="link"
            tabIndex={0}
            title={ENTITY_TITLES[n.kind](label)}
            onClick={act}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                act();
              }
            }}
          >
            {inner}
          </span>
        );
      }
      if (n.t === "strong") return <strong key={kk}>{renderNodes(n.kids, str, map, kk)}</strong>;
      if (n.t === "em") return <em key={kk}>{renderNodes(n.kids, str, map, kk)}</em>;
      if (n.t === "link")
        return SAFE_HREF.test(n.href) ? (
          <a key={kk} href={n.href} target="_blank" rel="noreferrer noopener">
            {renderNodes(n.kids, str, map, kk)}
          </a>
        ) : (
          <span key={kk}>{renderNodes(n.kids, str, map, kk)}</span>
        );
      return null;
    });

  const inline = (lines, key) => {
    const { str, map } = joined(lines);
    return renderNodes(parseInline(str, 0, str.length), str, map, key);
  };

  const renderBlocks = (list, key, tight) =>
    list.map((b, k) => {
      const kk = key + "_" + k;
      switch (b.type) {
        case "h": {
          const H = "h" + Math.min(b.level, 6);
          return (
            <H key={kk} className="md-h">
              {inline(b.lines, kk)}
            </H>
          );
        }
        case "p":
          return tight ? <span key={kk}>{inline(b.lines, kk)}</span> : <p key={kk}>{inline(b.lines, kk)}</p>;
        case "hr":
          return <hr key={kk} />;
        case "quote":
          return <blockquote key={kk}>{renderBlocks(b.blocks, kk)}</blockquote>;
        case "code": {
          const { str, map } = joined(b.lines);
          return (
            <pre key={kk}>
              <code>{leaf(str, map, 0, str.length, kk)}</code>
            </pre>
          );
        }
        case "list": {
          const Tag = b.ordered ? "ol" : "ul";
          return (
            <Tag key={kk} start={b.ordered && b.start !== 1 ? b.start : undefined}>
              {b.items.map((item, j) => (
                <li key={j}>{renderBlocks(item, kk + "i" + j, item.filter((x) => x.type === "p").length <= 1)}</li>
              ))}
            </Tag>
          );
        }
        case "table":
          return (
            <div key={kk} className="md-table">
              <table>
                <thead>
                  <tr>
                    {b.head.map((c, j) => (
                      <th key={j} style={{ textAlign: b.aligns[j] }}>
                        {inline([c], kk + "h" + j)}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {b.rows.map((row, r) => (
                    <tr key={r}>
                      {row.map((c, j) => (
                        <td key={j} style={{ textAlign: b.aligns[j] }}>
                          {inline([c], kk + "r" + r + "c" + j)}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          );
        default:
          return null;
      }
    });

  return <>{renderBlocks(blocks, "b")}</>;
}
