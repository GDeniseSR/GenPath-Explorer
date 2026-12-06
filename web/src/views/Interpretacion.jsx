import { useEffect, useMemo } from "react";
import { useApp } from "../AppContext.jsx";
import { AnalysisGate, DataTable, GeneChips, TypePill } from "../components/common.jsx";
import { useOpenSettings } from "../components/Settings.jsx";
import Help from "../components/Help.jsx";
import { fmtS, pretty } from "../lib/format.js";
import { copyText } from "../lib/clipboard.js";
import { Markdown, locateInSections, stripEntityTags } from "../lib/markdown.jsx";
import {
  CHECK_LABELS,
  JUDGE_CHECKS,
  PROVIDER_ERROR_LABELS,
  ROLE_LABELS,
  SECTION_LABELS,
  SEVERITY_LABELS,
  STEP_LABELS,
  providerLabel,
} from "../lib/messages.js";

export default function Interpretacion() {
  return (
    <AnalysisGate minTypes={2}>
      <Content />
    </AnalysisGate>
  );
}

// cached_at llega como "YYYY-MM-DD HH:MM:SS" en UTC (sin zona).
function fmtSaved(iso) {
  if (!iso) return "";
  const d = new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(iso) ? iso : iso.replace(" ", "T") + "Z");
  return isNaN(d) ? iso : d.toLocaleString("es-ES", { dateStyle: "long", timeStyle: "short" });
}

const modelName = (m) => (m ? `${providerLabel(m.provider)} · ${m.model_id}` : "");

function progressText(p) {
  if (!p) return "Preparando la interpretación…";
  const section = p.section ? ` · ${SECTION_LABELS[p.section] || p.section}` : "";
  if (p.step === "correcting") return `Corrigiendo, intento ${p.correction || 1}${section}…`;
  return `${STEP_LABELS[p.step] || p.step}${section}…`;
}

// Un mismo modelo puede fallar en varias secciones con el mismo error: se muestra una vez, con el numero de veces.
function dedupeProviderErrors(list) {
  const seen = new Map();
  list.forEach((e) => {
    const k = [e.kind, e.role, e.provider, e.model_id, e.message].join("|");
    if (seen.has(k)) seen.get(k).times++;
    else seen.set(k, { e, times: 1 });
  });
  return [...seen.values()];
}

function fallbackText(f) {
  const where = f.step === "generating" ? "al redactar" : f.step === "judging" ? "al revisar" : "al corregir";
  const section = f.section ? ` (${SECTION_LABELS[f.section] || f.section})` : "";
  return `Cambio de modelo ${where}${section}: de ${modelName(f.from_model)} a ${modelName(f.to_model)}. Motivo: ${(PROVIDER_ERROR_LABELS[f.reason] || f.reason).toLowerCase()}.`;
}

// Errores ordenados por gravedad (criticos y graves primero; los menores van aparte).
function bySeverity(list) {
  return {
    serious: list.filter((e) => e.severity === "critical").concat(list.filter((e) => e.severity === "serious")),
    minor: list.filter((e) => e.severity === "minor"),
  };
}

function ErrorItem({ e, located }) {
  return (
    <li className={"xerr " + e.severity}>
      <span className="sevtag">{SEVERITY_LABELS[e.severity]}</span> <b>{CHECK_LABELS[e.check] || e.check}</b>
      <span className="small">{JUDGE_CHECKS.includes(e.check) ? " (juez)" : " (comprobación automática)"}</span>
      <div>{e.message}</div>
      {e.excerpt && <div className="small">Fragmento: «{stripEntityTags(e.excerpt)}»{!located && " (no se localiza en el texto actual)"}</div>}
    </li>
  );
}

// Lista de errores de una zona (general o de una seccion): primero los criticos y graves, y las
// observaciones menores recogidas en un desplegable.
function ErrorList({ list, located }) {
  if (!list.length) return null;
  const { serious, minor } = bySeverity(list);
  const items = (arr) => (
    <ul className="xerrs">
      {arr.map((e, i) => (
        <ErrorItem key={i} e={e} located={located.has(e)} />
      ))}
    </ul>
  );
  return (
    <>
      {serious.length > 0 && items(serious)}
      {minor.length > 0 && (
        <details className="minor">
          <summary>
            {minor.length} {minor.length === 1 ? "observación menor" : "observaciones menores"}
          </summary>
          {items(minor)}
        </details>
      )}
    </>
  );
}

function Content() {
  const { interp, selected, explSettings, openPathway, openGene, openCellType, toast } = useApp();
  const openSettings = useOpenSettings();
  const settings = explSettings.settings;
  const noGenerator = !!settings && !settings.generator;
  const judgeModel = settings && settings.use_judge && settings.judge ? settings.judge : null;
  const phase = interp.phase;
  const r = interp.result;
  const failure = interp.failure;
  const errors = useMemo(() => (r ? r.verification.errors : []), [r]);
  const checkCached = interp.checkCached;

  // Secciones del texto (resumen, similitudes...). Si el backend no las enviara, se dibuja el texto entero.
  const sections = useMemo(() => {
    if (!r) return [];
    if (Array.isArray(r.sections) && r.sections.length) return r.sections;
    return [{ id: "__all", title: null, text: r.text }];
  }, [r]);
  const sectioned = !!r && sections.length > 0 && sections[0].id !== "__all";
  const loc = useMemo(
    () => (r ? locateInSections(sections, errors, (e) => `${SEVERITY_LABELS[e.severity]}: ${e.message}`) : null),
    [r, sections, errors]
  );
  // Cada error va en su seccion; los generales (y los de una seccion que no existe) van arriba.
  const ids = new Set(sections.map((x) => x.id));
  const generalErrors = sectioned ? errors.filter((e) => !e.section || !ids.has(e.section)) : errors;
  const errorsOf = (id) => (sectioned ? errors.filter((e) => e.section === id) : []);

  // Los nombres del texto (tipos celulares, genes, rutas) son enlaces
  const entities = useMemo(
    () => ({
      pw: (id) => openPathway(id),
      g: (sym) => openGene(sym),
      c: (name) => openCellType(name),
    }),
    [openPathway, openGene, openCellType]
  );

  const facts = r ? r.facts : null;
  const factPathways = facts && Array.isArray(facts.pathways) ? facts.pathways : [];

  // Al abrir la pestana (y cuando cambian datos, filtros o ajustes): si ya hay una interpretacion
  // guardada se muestra sin llamar al modelo.
  useEffect(() => {
    if (settings) checkCached();
  }, [settings, interp.resetKey, checkCached]);

  async function copy(text, done) {
    const ok = await copyText(text);
    toast(ok ? done : "No se pudo copiar el texto");
  }

  return (
    <section className="view active">
      <div className="card" data-tour="interp">
        <div className="toolbar">
          <h3 style={{ margin: 0 }}>
            Interpretación
            <Help id="interp" />
          </h3>
          {phase === "loading" ? (
            <button className="ghost" onClick={interp.cancel}>
              Cancelar
            </button>
          ) : (
            <button
              className="primary"
              disabled={!settings || noGenerator || selected.length < 2}
              onClick={() => interp.generate({ refresh: !!r })}
              title={r ? "Escribe una interpretación nueva, aunque haya una guardada" : undefined}
            >
              {r ? "Generar de nuevo" : "Generar interpretación"}
            </button>
          )}
          <button className="ghost" disabled={!r || phase === "loading"} onClick={() => copy(stripEntityTags(r.text), "Texto copiado")}>
            Copiar texto
          </button>
          <button className="ghost" onClick={openSettings}>
            Ajustes del modelo
          </button>
          <Help id="interpButtons" />
        </div>
        {settings && (
          <div className="small modelinfo" data-tour="interp-models">
            <span>
              <b>Generador:</b> {settings.generator ? modelName(settings.generator) : "sin modelo"}
            </span>
            <span>
              <b>Juez:</b> {judgeModel ? modelName(judgeModel) : "sin juez"}
            </span>
          </div>
        )}

        {noGenerator && (
          <div className="warn">
            No hay un modelo generador configurado, así que no se puede generar la interpretación.{" "}
            <button className="linkbtn" onClick={openSettings}>
              Abrir los ajustes del modelo
            </button>
          </div>
        )}
        {interp.error && (
          <div className="errbox">
            {interp.error.message}
            {interp.error.status === 400 && (
              <>
                {" "}
                <button className="linkbtn" onClick={openSettings}>
                  Revisar la clave de API
                </button>
              </>
            )}
          </div>
        )}
        {interp.cancelled && <div className="info">La generación se canceló antes de terminar.</div>}
        {failure && (
          <div className="errbox">
            <b>No se pudo generar la interpretación.</b>{" "}
            {failure.partial
              ? "Se muestra el texto parcial que sí se llegó a generar; requiere revisión manual."
              : r
                ? "No se llegó a generar ningún texto nuevo; debajo sigue la interpretación anterior."
                : "No se llegó a generar ningún texto."}
            <ul className="xerrs">
              {dedupeProviderErrors(failure.errors && failure.errors.length ? failure.errors : [failure.error]).map(({ e, times }, i) => (
                <li key={i} className="xerr critical">
                  <b>{PROVIDER_ERROR_LABELS[e.kind] || e.kind}</b>
                  <span className="small">
                    {" "}
                    · modelo {ROLE_LABELS[e.role] || e.role}: {providerLabel(e.provider)} · {e.model_id}
                    {times > 1 && ` · ×${times}`}
                  </span>
                  <div>{e.message}</div>
                </li>
              ))}
            </ul>
            {(failure.errors || [failure.error]).some((e) => e.kind === "auth") && (
              <button className="linkbtn" onClick={openSettings}>
                Revisar la clave de API
              </button>
            )}
          </div>
        )}

        {/* Avisos fijos, antes del texto */}
        <div className="warn">Texto generado por IA. Revisar antes de usarlo.</div>

        {phase === "loading" && (
          <div className="info" role="status" aria-live="polite">
            {progressText(interp.progress)}
          </div>
        )}
        {phase === "loading" &&
          interp.fallbacks.map((f, i) => (
            <div key={i} className="warn">
              {fallbackText(f)}
            </div>
          ))}

        {/* Estado de la interpretacion (verificacion, tiempo, cambios de modelo, fecha de guardado), antes del texto */}
        {r && phase !== "loading" && (
          <div className="istate">
            {r.verification.verified ? (
              <div className="okbox">
                Texto verificado
                {r.verification.judge_used ? " (con juez)" : " (solo comprobaciones automáticas, sin juez)"}.
                {r.verification.corrections_used > 0 && ` Se aplicaron ${r.verification.corrections_used} ${r.verification.corrections_used === 1 ? "corrección automática" : "correcciones automáticas"}.`}
              </div>
            ) : (
              <div className="errbox">
                <b>No verificada: requiere revisión manual.</b> Quedan errores críticos o graves tras{" "}
                {r.verification.corrections_used} {r.verification.corrections_used === 1 ? "corrección" : "correcciones"}. Revisa los fragmentos marcados antes de usar el texto.
              </div>
            )}
            {r.time_limit && (
              <div className="warn">
                <b>Se agotó el tiempo.</b>
                {r.time_limit.sections_filled_by_code.length > 0 &&
                  ` ${r.time_limit.sections_filled_by_code.map((x) => SECTION_LABELS[x] || x).join(", ")}: se han listado directamente a partir de los datos, sin que las redactara el modelo.`}
                {r.time_limit.judge_timed_out && " El juez no llegó a revisar el texto."} Esta interpretación no se guarda: se volverá a generar la próxima vez.
              </div>
            )}
            {r.fallbacks && r.fallbacks.length > 0 && (
              <details className="minor">
                <summary>
                  Se cambió de modelo {r.fallbacks.length} {r.fallbacks.length === 1 ? "vez" : "veces"} durante la generación
                </summary>
                <ul className="xerrs">
                  {r.fallbacks.map((f, i) => (
                    <li key={i} className="xerr minor">
                      {fallbackText(f)}
                      {f.message && <div className="small">{f.message}</div>}
                    </li>
                  ))}
                </ul>
              </details>
            )}
            {r.cached_at && (
              <div className="info">
                Interpretación guardada el {fmtSaved(r.cached_at)}. Pulsa «Generar de nuevo» para escribir una nueva.
              </div>
            )}
            {generalErrors.length > 0 && (
              <div className="egroup">
                <div className="egrouptitle">{sectioned ? "Errores generales" : "Errores del texto"}</div>
                <ErrorList list={generalErrors} located={loc.located} />
              </div>
            )}
          </div>
        )}

        <div className="llm">
          {phase === "loading" ? (
            <div className="skel">
              <i></i>
              <i></i>
              <i></i>
              <i style={{ width: "60%" }}></i>
            </div>
          ) : r ? (
            sections.map((sec) => {
              const mine = errorsOf(sec.id);
              return (
                <div key={sec.id} className="isec" id={"isec-" + sec.id}>
                  {sectioned && (
                    <div className="sechead">
                      <h2 className="md-h">{sec.title}</h2>
                      <button className="linkbtn" title="Copiar el texto de esta sección" onClick={() => copy(sec.title + "\n" + stripEntityTags(sec.text), "Sección copiada")}>
                        Copiar sección
                      </button>
                    </div>
                  )}
                  <Markdown text={sec.text} ranges={loc.perSection.get(sec.id) || []} entities={entities} />
                  {mine.length > 0 && (
                    <div className="secerrs">
                      <ErrorList list={mine} located={loc.located} />
                    </div>
                  )}
                </div>
              );
            })
          ) : (
            "Pulsa “Generar interpretación”."
          )}
        </div>
        {r && phase !== "loading" && <p className="small">Los nombres de tipos celulares, rutas y genes del texto son enlaces: la ruta abre la pestaña Ruta, el gen su ficha y el tipo celular Comparar tipos.</p>}
      </div>

      <div className="card">
        <h3>
          Datos que usó el modelo
          <Help id="interpFacts" />
        </h3>
        <p className="small">Rutas, patrones y genes comunes que el modelo tenía permitido citar.</p>
        <DataTable
          columns={[
            { label: "Ruta", cls: "l xl", val: (p) => pretty(p.pathway_id), render: (p) => <b>{pretty(p.pathway_id)}</b> },
            { label: "Patrón", cls: "l", val: (p) => p.pattern, render: (p) => <TypePill t={p.pattern} /> },
            {
              label: "Tipos y NES",
              cls: "l",
              val: (p) => p.cell_types.map((c) => c.name).join(","),
              render: (p) => p.cell_types.map((c) => `${c.name} ${fmtS(c.nes, 2)}`).join(", "),
            },
            {
              label: "Genes comunes",
              cls: "l",
              val: (p) => (p.common_genes ? p.common_genes.length : null),
              render: (p) => (p.common_genes ? <GeneChips genes={p.common_genes} max={8} /> : <span className="small">no calculable</span>),
            },
            { label: "% común", val: (p) => p.pct_common_over_union, render: (p) => (p.pct_common_over_union == null ? "-" : p.pct_common_over_union + " %") },
          ]}
          rows={factPathways}
          empty={r ? "Ninguna." : "Se rellena al generar la interpretación."}
          rowProps={(p) => ({ className: "rowc", title: "Clic: abrir esta ruta en la pestaña Ruta", onClick: () => openPathway(p.pathway_id) })}
        />
        {facts && (
          <details style={{ marginTop: 10 }}>
            <summary>Datos completos (JSON)</summary>
            <pre className="formula">{JSON.stringify(facts, null, 2)}</pre>
          </details>
        )}
      </div>
    </section>
  );
}
