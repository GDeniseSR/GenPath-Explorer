import { useState } from "react";
import { useApp } from "../AppContext.jsx";
import { AnalysisGate, CardTools, NsPill, TypePill } from "../components/common.jsx";
import { Heatmap, CountBars, buildHeatSeq } from "../components/charts.jsx";
import Help from "../components/Help.jsx";
import ShowAll from "../components/ShowAll.jsx";
import { api } from "../api/client.js";
import { useQuery } from "../hooks/useQuery.js";
import { RELAXED, analysisBody } from "../lib/filters.js";

const LABELS = { padj: "significación máxima", nes: "|NES| mínimo", dir: "sentido", q: "filtro por nombre" };
const pl = (n, one, many) => (n === 1 ? one : many);

export default function Panorama() {
  const { model, selected, ds, ver, an, aq, apiFilters, filters, setFilters, resetFilters, view, openPathway, hasData } = useApp();
  const [hsort, setHsort] = useState("auto");
  const [allRows, setAllRows] = useState(false); // Ver todo: dibuja todas las rutas sin tocar el ajuste de la barra lateral

  // Estado vacio: se pregunta al servidor cuantas rutas habria al relajar cada filtro por separado.
  const empty = !!an && an.patterns.length === 0;
  const relaxKeys = Object.keys(RELAXED).filter((k) => apiFilters[k] !== RELAXED[k] && apiFilters[k] !== null);
  const rq = useQuery(
    empty && relaxKeys.length ? `relax|${ds}|${ver}|${model.coll}|${selected.join("\u0001")}|${JSON.stringify(apiFilters)}` : null,
    async (signal) =>
      Promise.all(
        relaxKeys.map(async (k) => {
          const r = await api.analysis(ds, analysisBody(model.coll, selected, { ...apiFilters, [k]: RELAXED[k] }), { signal });
          return { k, l: LABELS[k], v: RELAXED[k], n: r.patterns.length };
        })
      )
  );

  if (!hasData || !an) return <AnalysisGate />;

  const sel = an.cts;
  const withD = sel.filter((c) => c.significantCount > 0).length;
  const count = (t) => an.patterns.filter((p) => p.pattern === t).length;
  const same = count("same");
  const opp = count("opposite");
  const mixed = count("mixed");
  const { seq, total, shown } = buildHeatSeq(an, allRows ? { ...filters, maxRows: Infinity } : filters, hsort);

  let relax = null;
  if (empty && rq.data) {
    const best = rq.data.slice().sort((x, y) => y.n - x.n)[0];
    relax = best && best.n ? best : null;
  }

  return (
    <section className="view active">
      <p className="abstract" data-tour="abstract">
        Con los filtros actuales, <b>{withD} de {sel.length}</b> tipos celulares {pl(withD, "presenta", "presentan")} rutas significativas
        {sel.length - withD > 0 && <> ({sel.length - withD} {pl(sel.length - withD, "carece", "carecen")} de ellas)</>}.
        {an.patterns.length > 0 ? (
          <>
            {" "}
            <b>{an.patterns.length}</b> de las {an.pathwayIds.length} {pl(an.pathwayIds.length, "ruta presente", "rutas presentes")} en los datos {pl(an.patterns.length, "resulta significativa", "resultan significativas")} en al menos un tipo. De ellas,{" "}
            <b>{same}</b> {pl(same, "se repite", "se repiten")} con el mismo sentido en dos o más tipos, <b>{opp}</b> {pl(opp, "cambia", "cambian")} de sentido entre dos tipos y <b>{mixed}</b> {pl(mixed, "es mixta", "son mixtas")} (3 o más tipos con ambos sentidos).
          </>
        ) : (
          <> Ninguna de las {an.pathwayIds.length} rutas de los datos cumple los criterios.</>
        )}
      </p>

      <div className="grid2w">
        <div className="card" data-tour="heat">
          <div className="toolbar">
            <h3>
              Rutas por tipo celular (NES)
              <Help id="heat" />
            </h3>
            <label className="small" style={{ marginLeft: "auto" }}>
              Ordenar{" "}
              <select className="mini" value={hsort} onChange={(e) => setHsort(e.target.value)}>
                <option value="auto">Por defecto</option>
                <option value="nes">Mayor |NES|</option>
                <option value="sig">Significación</option>
                <option value="ct">Tipo celular</option>
              </select>
            </label>
            <Help id="heatSort" />
          </div>
          <div id="heat">
            {seq.length ? (
              <Heatmap seq={seq} selectedPw={view.pw} onOpen={openPathway} />
            ) : (
              <div className="emptyst">
                <b>Ninguna ruta cumple los filtros actuales.</b>
                <p>
                  {rq.loading ? (
                    "Comprobando qué filtro conviene relajar..."
                  ) : relax ? (
                    <>
                      El filtro que más restringe es <b>{relax.l}</b>. Al relajarlo aparecen <b>{relax.n}</b> rutas.
                    </>
                  ) : (
                    "Prueba a incluir más tipos celulares o a cambiar de colección."
                  )}
                </p>
                {relax && (
                  <>
                    <button className="primary" onClick={() => setFilters({ [relax.k]: relax.v })}>
                      Relajar {relax.l}
                    </button>{" "}
                  </>
                )}
                <button className="ghost" onClick={resetFilters}>
                  Restablecer filtros
                </button>
              </div>
            )}
          </div>
          <div className="legend">
            <span>Suprimida (NES -2.6)</span>
            <div className="grad"></div>
            <span>Enriquecida (NES +2.6)</span>
          </div>
          <div className="legend">
            <span className="faintsw"></span>
            <span>en la tabla pero no significativa</span>
            <span className="hatchsw"></span>
            <span>no está en la tabla de ese tipo</span>
          </div>
          <div className="legend">
            <span>* significación menor de 0.05, ** menor de 0.01, *** menor de 0.001.</span>
            <span>Clic en el nombre de una fila para abrir la ruta en la pestaña Ruta.</span>
          </div>
          <ShowAll
            limit={Math.min(total, filters.maxRows)}
            total={total}
            what="rutas"
            all={allRows}
            onToggle={() => setAllRows(!allRows)}
            note={`El límite viene de «Rutas en el mapa» (${filters.maxRows}) en la barra lateral.`}
          />
          <p className="small">Los nombres largos se abrevian en el gráfico; pasa el ratón por la fila para verlos enteros.</p>
          <CardTools
            chartId="heat"
            help={["Mapa de calor", "Cada fila es una ruta y cada columna un tipo celular. El color indica el NES: rojo, enriquecida; azul, suprimida. Los asteriscos indican la significación del archivo (p ajustado, q valor o p valor). Clic en una fila para abrir la ruta."]}
          />
        </div>

        <div>
          <div className="card" data-tour="bars">
            <h3>
              Rutas significativas por tipo
              <Help id="bars" />
            </h3>
            <div id="bars">
              <CountBars />
            </div>
            <div className="legend">
              <span className="tag">
                <span className="dot up"></span> Enriquecidas
              </span>
              <span className="tag">
                <span className="dot down"></span> Suprimidas
              </span>
            </div>
            <CardTools chartId="bars" help={["Rutas significativas por tipo", "Número de rutas enriquecidas (rojo) y suprimidas (azul) en cada tipo celular con los filtros actuales."]} />
          </div>
          <div className="info">Ausente no significa sin cambio.</div>
          <p className="small">
            Patrón de cada ruta entre tipos: <Help id="patterns" />
          </p>
          <div className="legend" style={{ marginTop: 2 }}>
            <TypePill t="same" />
            <TypePill t="opposite" />
            <TypePill t="mixed" />
            <TypePill t="specific" />
            <NsPill />
          </div>
        </div>
      </div>
    </section>
  );
}
