import { lazy, Suspense, useState } from "react";
import type { Summary } from "./v2_charts";
import type { ChartSpec } from "./visualization_studio";
const CustomChart = lazy(() =>
  import("./visualization_studio").then((module) => ({
    default: module.VisualizationStudio,
  })),
);
const Charts = lazy(() =>
  import("./v2_charts").then((m) => ({ default: m.DatasetCharts })),
);
const ForecastPanel = lazy(() =>
  import("./forecast_panel").then((module) => ({
    default: module.ForecastPanel,
  })),
);
const ScenarioStudio = lazy(() =>
  import("./scenarios").then((module) => ({ default: module.ScenarioStudio })),
);
const InsightHistory = lazy(() =>
  import("./insight_history").then((module) => ({
    default: module.InsightHistory,
  })),
);
export type WidgetLayout = { id: string; width: number; height: number };
export function DashboardLayout({
  summary,
  widgets,
  layout,
  onWidgets,
  onLayout,
  base,
  columns,
  chartSpecs = {},
  filters = {},
  onCrossFilter,
  project,
  forecastRunIds = [],
  textContent = "",
}: {
  summary: Summary;
  widgets: string[];
  layout: WidgetLayout[];
  onWidgets: (w: string[]) => void;
  onLayout: (l: WidgetLayout[]) => void;
  base: string;
  columns: string[];
  chartSpecs?: Record<string, ChartSpec>;
  filters?: Record<string, string>;
  onCrossFilter?: (column: string, value: string) => void;
  project: string;
  forecastRunIds?: string[];
  textContent?: string;
}) {
  const [drag, Drag] = useState("");
  function change(id: string, update: Partial<WidgetLayout>) {
    const current = layout.find((l) => l.id === id) ?? {
      id,
      width: 1,
      height: 360,
    };
    onLayout([...layout.filter((l) => l.id !== id), { ...current, ...update }]);
  }
  function move(id: string, to: string) {
    if (id === to) return;
    const result = widgets.filter((w) => w !== id);
    result.splice(result.indexOf(to), 0, id);
    onWidgets(result);
    Drag("");
  }
  return (
    <div className="v2-dashboard-grid">
      {widgets.map((w, i) => {
        const l = layout.find((l) => l.id === w) ?? {
          id: w,
          width: 1,
          height: 360,
        };
        return (
          <article
            className="v2-layout-widget"
            key={w}
            style={{ gridColumn: `span ${l.width}`, minHeight: l.height }}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              if (drag) move(drag, w);
            }}
          >
            <div className="v2-layout-controls">
              <button
                type="button"
                className="secondary-button"
                draggable
                onDragStart={() => Drag(w)}
                onDragEnd={() => Drag("")}
                aria-label={`Seret widget ${w}`}
              >
                ⠿ {chartSpecs[w]?.title ?? w}
              </button>
              <button
                type="button"
                className="secondary-button"
                disabled={i === 0}
                onClick={() => move(w, widgets[i - 1])}
              >
                Pindah sebelumnya
              </button>
              <label>
                Lebar {chartSpecs[w]?.title ?? w}
                <select
                  value={l.width}
                  onChange={(e) => change(w, { width: Number(e.target.value) })}
                >
                  <option value={1}>Setengah</option>
                  <option value={2}>Penuh</option>
                </select>
              </label>
              <label>
                Tinggi {chartSpecs[w]?.title ?? w}
                <input
                  type="range"
                  min={280}
                  max={800}
                  step={20}
                  value={l.height}
                  onChange={(e) =>
                    change(w, { height: Number(e.target.value) })
                  }
                />
                {l.height}px
              </label>
            </div>
            <div style={{ minHeight: l.height - 90 }}>
              <Suspense fallback={<p>Memuat widget...</p>}>
                {w === "text" ? <section aria-label="Catatan dashboard"><h3>Catatan dashboard</h3><p style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>{textContent || "Belum ada catatan."}</p></section> : w === "forecasts" ? (
                  <ForecastPanel project={project} runIds={forecastRunIds} />
                ) : w === "scenario" ? (
                  <ScenarioStudio
                    project={project}
                    dataset={summary.dataset_id}
                    revision={summary.revision_id}
                  />
                ) : w === "insight_history" ? (
                  <InsightHistory
                    project={project}
                    revisionSignal={summary.revision_id}
                  />
                ) : w === "table" ? (
                  <CustomChart
                    base={base}
                    revision={summary.revision_id}
                    columns={columns}
                    initial={{
                      type: "table",
                      title: "Detail record terpin",
                      dimension: columns[0],
                      aggregation: "count",
                    }}
                    embedded
                    globalFilters={filters}
                  />
                ) : chartSpecs[w] ? (
                  <CustomChart
                    key={w + JSON.stringify(chartSpecs[w])}
                    base={
                      chartSpecs[w].dataset_id
                        ? base.replace(
                            /\/datasets\/[^/]+$/,
                            "/datasets/" + chartSpecs[w].dataset_id,
                          )
                        : base
                    }
                    revision={chartSpecs[w].revision_id ?? summary.revision_id}
                    columns={columns}
                    initial={chartSpecs[w]}
                    embedded
                    globalFilters={filters}
                    onCrossFilter={onCrossFilter}
                  />
                ) : (
                  <Charts summary={summary} widgets={[w]} />
                )}
              </Suspense>
            </div>
          </article>
        );
      })}
    </div>
  );
}
