import { chartTypes } from "./chart_types";
export { chartTypes } from "./chart_types";
import { useEffect, useRef, useState, lazy, Suspense } from "react";
import ReactECharts from "echarts-for-react";
import "echarts-wordcloud";
import { ApiError } from "./api";
import { chartRequest } from "./chart_requests";
const Map = lazy(() =>
  import("./dataset_geography").then((m) => ({ default: m.DatasetGeography })),
);
type Group = { name: string; group: string; value: number | null };
type ChartData = {
  revision_id: string;
  is_synthetic: boolean;
  filtered_rows: number;
  groups: Group[];
  dimension_groups: { name: string; value: number | null }[];
  group_count: number;
  groups_truncated: boolean;
  histogram: { name: string; value: number }[];
  boxplot: number[];
  points: number[][];
  ohlc: { date: string; values: number[] }[];
  words: { name: string; value: number }[];
  preview: Record<string, unknown>[];
  columns: string[];
};

function options(type: string, d: ChartData) {
  const groups = d.groups.filter((g) => g.value !== null),
    names = [...new Set(groups.map((g) => g.name))],
    categories = [...new Set(groups.map((g) => g.group))];
  const category = { type: "category", data: names },
    value = { type: "value" },
    values = names.map(
      (n) => d.dimension_groups.find((g) => g.name === n)?.value ?? 0,
    );
  const base = {
    tooltip: { trigger: "item", renderMode: "richText" },
    legend: { bottom: 0 },
    grid: { left: 65, right: 35, top: 50, bottom: 80 },
    toolbox: {
      feature: {
        saveAsImage: { title: "Unduh PNG" },
        restore: { title: "Reset" },
      },
    },
    dataZoom: [{ type: "inside" }, { type: "slider", bottom: 25 }],
  };
  if (["bar", "line", "area", "horizontal_bar"].includes(type))
    return {
      ...base,
      xAxis: type === "horizontal_bar" ? value : category,
      yAxis: type === "horizontal_bar" ? category : value,
      series: [
        {
          name: "Nilai agregat",
          type: ["line", "area"].includes(type) ? "line" : "bar",
          areaStyle: type === "area" ? {} : undefined,
          data: values,
        },
      ],
    };
  if (["grouped_bar", "stacked_bar"].includes(type)) {
    if (!d.groups.some((g) => g.group))
      throw Error("Pilih kolom grouping berbeda dari dimensi.");
    return {
      ...base,
      xAxis: category,
      yAxis: value,
      series: categories.map((c) => ({
        name: c,
        type: "bar",
        stack: type === "stacked_bar" ? "total" : undefined,
        data: names.map(
          (n) => groups.find((g) => g.name === n && g.group === c)?.value ?? 0,
        ),
      })),
    };
  }
  if (["pie", "donut"].includes(type))
    return {
      ...base,
      dataZoom: [],
      series: [
        {
          type: "pie",
          radius: type === "donut" ? ["42%", "68%"] : "68%",
          data: names.map((name, i) => ({ name, value: values[i] })),
        },
      ],
    };
  if (["scatter", "bubble"].includes(type)) {
    if (!d.points.length)
      throw Error("Pilih dimensi dan metric numerik untuk scatter/bubble.");
    return {
      ...base,
      xAxis: value,
      yAxis: value,
      series: [
        {
          type: "scatter",
          data: d.points,
          symbolSize:
            type === "bubble"
              ? (v: number[]) => Math.min(35, 5 + Math.sqrt(Math.abs(v[1])))
              : 8,
        },
      ],
    };
  }
  if (type === "histogram") {
    if (!d.histogram.length)
      throw Error("Pilih metric numerik untuk histogram.");
    return {
      ...base,
      xAxis: { type: "category", data: d.histogram.map((b) => b.name) },
      yAxis: value,
      series: [
        {
          type: "bar",
          barCategoryGap: 0,
          data: d.histogram.map((b) => b.value),
        },
      ],
    };
  }
  if (type === "boxplot") {
    if (!d.boxplot.length) throw Error("Pilih metric numerik untuk boxplot.");
    return {
      ...base,
      xAxis: { type: "category", data: ["Metric"] },
      yAxis: value,
      series: [{ type: "boxplot", data: [d.boxplot] }],
    };
  }
  if (type === "heatmap") {
    if (categories.length === 1 && categories[0] === "")
      throw Error("Heatmap memerlukan grouping.");
    return {
      ...base,
      dataZoom: [],
      xAxis: category,
      yAxis: { type: "category", data: categories },
      visualMap: {
        min: Math.min(...values, 0),
        max: Math.max(...groups.map((g) => g.value ?? 0), 1),
        calculable: true,
        orient: "horizontal",
        bottom: 0,
      },
      series: [
        {
          type: "heatmap",
          data: groups.map((g) => [
            names.indexOf(g.name),
            categories.indexOf(g.group),
            g.value,
          ]),
        },
      ],
    };
  }
  if (type === "calendar_heatmap") {
    const days = names;
    if (!days.every((s) => /^\d{4}-\d{2}-\d{2}$/.test(s)))
      throw Error(
        "Calendar heatmap memerlukan dimensi tanggal YYYY-MM-DD. Gunakan transformasi tanggal untuk timestamp.",
      );
    const daily = new globalThis.Map<string, number>();
    days.forEach((s, i) => daily.set(s, (daily.get(s) ?? 0) + values[i]));
    return {
      ...base,
      dataZoom: [],
      calendar: {
        range: [days.slice().sort()[0], days.slice().sort().at(-1)],
        cellSize: ["auto", 18],
        left: 70,
        right: 20,
      },
      visualMap: {
        min: 0,
        max: Math.max(...daily.values(), 1),
        bottom: 0,
        orient: "horizontal",
      },
      series: [
        {
          type: "heatmap",
          coordinateSystem: "calendar",
          data: [...daily.entries()],
        },
      ],
    };
  }
  if (type === "radar")
    return {
      ...base,
      dataZoom: [],
      radar: {
        indicator: names
          .slice(0, 12)
          .map((name) => ({ name, max: Math.max(...values, 1) })),
      },
      series: [
        {
          type: "radar",
          data: [
            { name: "Agregat dengan satuan sama", value: values.slice(0, 12) },
          ],
        },
      ],
    };
  if (type === "gauge")
    return {
      ...base,
      dataZoom: [],
      series: [
        {
          type: "gauge",
          min: Math.min(...values, 0),
          max: Math.max(...values, 1),
          detail: { formatter: "{value}" },
          data: [{ name: names[0] ?? "Tidak ada data", value: values[0] ?? 0 }],
        },
      ],
    };
  if (["funnel", "treemap", "wordcloud"].includes(type)) {
    const actual =
      type === "wordcloud"
        ? d.words
        : names.map((name, i) => ({ name, value: values[i] }));
    if (!actual.length)
      throw Error(
        "Word cloud memerlukan dimensi text/content/title/description.",
      );
    if (actual.some((v) => v.value < 0))
      throw Error("Visualisasi ini memerlukan nilai non-negatif.");
    return {
      ...base,
      dataZoom: [],
      series: [
        {
          type: type === "wordcloud" ? "wordCloud" : type,
          data: actual,
          ...(type === "wordcloud"
            ? {
                sizeRange: [12, 55],
                rotationRange: [0, 0],
                shape: "circle",
                textStyle: { fontFamily: "sans-serif" },
              }
            : {}),
        },
      ],
    };
  }
  if (type === "sunburst") {
    if (!groups.some((g) => g.group))
      throw Error("Sunburst memerlukan dua dimensi hierarki.");
    return {
      ...base,
      dataZoom: [],
      series: [
        {
          type: "sunburst",
          radius: [0, "80%"],
          data: names.map((name) => ({
            name,
            children: groups
              .filter((g) => g.name === name)
              .map((g) => ({ name: g.group, value: g.value })),
          })),
        },
      ],
    };
  }
  if (["sankey", "network"].includes(type)) {
    if (!groups.some((g) => g.group))
      throw Error("Pilih dimensi sumber dan grouping tujuan.");
    const nodes = [...new Set(groups.flatMap((g) => [g.name, g.group]))];
    if (groups.some((g) => (g.value ?? 0) < 0))
      throw Error("Hubungan memerlukan bobot non-negatif.");
    if (type === "sankey") {
      const edges = new globalThis.Map<string, string[]>();
      groups.forEach((g) =>
        edges.set(g.name, [...(edges.get(g.name) ?? []), g.group]),
      );
      const visiting = new Set<string>(),
        visited = new Set<string>();
      function visit(n: string): boolean {
        if (visiting.has(n)) return false;
        if (visited.has(n)) return true;
        visiting.add(n);
        for (const target of edges.get(n) ?? [])
          if (!visit(target)) return false;
        visiting.delete(n);
        visited.add(n);
        return true;
      }
      if (!nodes.every(visit))
        throw Error(
          "Sankey memerlukan graf tanpa siklus; gunakan Network untuk hubungan bersiklus.",
        );
    }
    return {
      ...base,
      dataZoom: [],
      series: [
        {
          type: type === "network" ? "graph" : "sankey",
          layout: type === "network" ? "force" : undefined,
          force: { repulsion: 140 },
          roam: true,
          label: { show: true },
          data: nodes.map((name) => ({ name })),
          links: groups.map((g) => ({
            source: g.name,
            target: g.group,
            value: g.value,
          })),
        },
      ],
    };
  }
  if (type === "waterfall") {
    let sum = 0;
    const bottoms = values.map((v) => {
      const b = v >= 0 ? sum : sum + v;
      sum += v;
      return b;
    });
    return {
      ...base,
      xAxis: category,
      yAxis: value,
      series: [
        {
          type: "bar",
          stack: "total",
          itemStyle: { color: "transparent" },
          emphasis: { itemStyle: { color: "transparent" } },
          data: bottoms,
        },
        {
          type: "bar",
          stack: "total",
          data: values.map((v) => ({
            value: Math.abs(v),
            itemStyle: { color: v >= 0 ? "#239a73" : "#db5b68" },
          })),
        },
      ],
    };
  }
  if (type === "candlestick") {
    if (!d.ohlc.length)
      throw Error(
        "Candlestick memerlukan dimensi published_at dan metric numerik; OHLC dihitung per hari dari observasi berurutan.",
      );
    return {
      ...base,
      xAxis: { type: "category", data: d.ohlc.map((v) => v.date) },
      yAxis: { type: "value", scale: true },
      series: [{ type: "candlestick", data: d.ohlc.map((v) => v.values) }],
    };
  }
  return null;
}
export type ChartSpec = {
  type: string;
  title: string;
  dimension: string;
  metric?: string | null;
  grouping?: string | null;
  aggregation: string;
  palette?: string;
  dataset_id?: string;
  revision_id?: string;
  x_axis_label?: string;
  y_axis_label?: string;
  show_legend?: boolean;
  show_tooltip?: boolean;
  descending?: boolean;
};
function withAppearance(option: Record<string, unknown>, xLabel: string, yLabel: string, tooltip: boolean) {
  const axis = (value: unknown, name: string): unknown => Array.isArray(value) ? value.map((item) => axis(item, name)) : value && typeof value === "object" ? { ...value, name, nameGap: 38 } : value;
  return { ...option, tooltip: { ...(option.tooltip as object ?? {}), show: tooltip, renderMode: "richText" }, ...(option.xAxis ? { xAxis: axis(option.xAxis, xLabel) } : {}), ...(option.yAxis ? { yAxis: axis(option.yAxis, yLabel) } : {}) };
}
export function VisualizationStudio({
  base,
  revision,
  columns,
  initial,
  embedded = false,
  globalFilters = {},
  onCrossFilter,
}: {
  base: string;
  revision: string;
  columns: string[];
  initial?: ChartSpec;
  embedded?: boolean;
  globalFilters?: Record<string, string>;
  onCrossFilter?: (column: string, value: string) => void;
}) {
  const [type, Type] = useState(initial?.type ?? "bar"),
    [dimension, D] = useState(initial?.dimension ?? columns[0] ?? ""),
    [metric, M] = useState(initial?.metric ?? ""),
    [group, G] = useState(initial?.grouping ?? ""),
    [aggregate, A] = useState(initial?.aggregation ?? "count"),
    [filter, F] = useState(""),
    [dateFrom, DateFrom] = useState(""),
    [dateTo, DateTo] = useState(""),
    [data, Data] = useState<ChartData | null>(null),
    [error, E] = useState(""),
    [legend, Legend] = useState(initial?.show_legend ?? true),
    [palette, Palette] = useState(initial?.palette ?? "green");
  const [xLabel, XLabel] = useState(initial?.x_axis_label ?? ""),
    [yLabel, YLabel] = useState(initial?.y_axis_label ?? ""),
    [tooltip, Tooltip] = useState(initial?.show_tooltip ?? true),
    [descending, Descending] = useState(initial?.descending ?? true);
  const filtersKey = JSON.stringify(globalFilters);
  const panel = useRef<HTMLElement>(null);
  useEffect(() => {
    D(initial?.dimension ?? columns[0] ?? "");
    M(initial?.metric ?? "");
    G(initial?.grouping ?? "");
    F("");
  }, [base]);
  useEffect(() => {
    if (!dimension) return;
    const abort = new AbortController();
    Data(null);
    E("");
    chartRequest<ChartData>(base + "/chart-data", {
      method: "POST",
      signal: abort.signal,
      body: JSON.stringify({
        revision_id: revision,
        dimension,
        metric: metric || null,
        grouping: group || null,
        aggregation: aggregate,
        descending,
        filter_column: filter ? dimension : null,
        filter_value: filter || null,
        date_from: JSON.parse(filtersKey).date_from || dateFrom || null,
        date_to: JSON.parse(filtersKey).date_to || dateTo || null,
        filters: Object.fromEntries(
          Object.entries(JSON.parse(filtersKey)).filter(
            ([key]) => !["date_from", "date_to"].includes(key),
          ),
        ),
      }),
    })
      .then((value) => { if (!abort.signal.aborted) Data(value); })
      .catch((e) => {
        if (!abort.signal.aborted)
          E(e instanceof ApiError ? e.message : "Visualisasi gagal.");
      });
    return () => abort.abort();
  }, [
    base,
    revision,
    dimension,
    metric,
    group,
    aggregate,
    descending,
    filter,
    dateFrom,
    dateTo,
    filtersKey,
  ]);
  let option: ReturnType<typeof options> = null,
    configurationError = "";
  if (data)
    try {
      option = options(type, data);
    } catch (e) {
      configurationError =
        e instanceof Error ? e.message : "Konfigurasi tidak sesuai.";
    }
  const select = (
    label: string,
    value: string,
    update: (s: string) => void,
    values: string[],
  ) => (
    <label>
      {label}
      <select value={value} onChange={(e) => update(e.target.value)}>
        <option value="">Pilih / tidak ada</option>
        {values.map((c) => (
          <option key={c}>{c}</option>
        ))}
      </select>
    </label>
  );
  function download() {
    if (!data) return;
    const blob = new Blob([JSON.stringify(data, null, 2)], {
        type: "application/json",
      }),
      url = URL.createObjectURL(blob),
      link = document.createElement("a");
    link.href = url;
    link.download = "pantau-chart-data.json";
    link.click();
    URL.revokeObjectURL(url);
  }
  return (
    <section className="v2-card" ref={panel}>
      <h2>{initial?.title || "Visualization Studio"}</h2>
      {!embedded && (
        <>
          <div className="v2-selectors">
            {select("Jenis visualisasi", type, Type, chartTypes)}
            {select(
              "Dimensi visualisasi",
              dimension,
              (s) => {
                D(s);
                F("");
              },
              columns,
            )}
            {select("Metric visualisasi", metric, M, columns)}
            {select("Grouping visualisasi", group, G, columns)}
            {select("Agregasi visualisasi", aggregate, A, [
              "count",
              "sum",
              "mean",
              "median",
              "min",
              "max",
              "unique",
            ])}
            {select("Palet", palette, Palette, ["green", "blue", "contrast"])}
            <label>Label sumbu X<input maxLength={100} value={xLabel} onChange={(event) => XLabel(event.target.value)} /></label>
            <label>Label sumbu Y<input maxLength={100} value={yLabel} onChange={(event) => YLabel(event.target.value)} /></label>
            <label className="v2-checkbox"><input type="checkbox" checked={tooltip} onChange={(event) => Tooltip(event.target.checked)} />Tampilkan tooltip</label>
            <label className="v2-checkbox"><input type="checkbox" checked={descending} onChange={(event) => Descending(event.target.checked)} />Urutkan nilai terbesar dahulu</label>
            <label>
              Tanggal grafik mulai
              <input
                type="date"
                value={dateFrom}
                max={dateTo || undefined}
                onChange={(event) => DateFrom(event.target.value)}
              />
            </label>
            <label>
              Tanggal grafik akhir
              <input
                type="date"
                value={dateTo}
                min={dateFrom || undefined}
                onChange={(event) => DateTo(event.target.value)}
              />
            </label>
          </div>
          <div className="v2-actions">
            <label className="v2-checkbox">
              <input
                type="checkbox"
                checked={legend}
                onChange={(e) => Legend(e.target.checked)}
              />
              Legend
            </label>
            <button
              className="secondary-button"
              disabled={!data}
              onClick={download}
            >
              Ekspor data grafik
            </button>
            <button
              className="secondary-button"
              onClick={() =>
                void panel.current
                  ?.requestFullscreen()
                  .catch(() => E("Fullscreen tidak diizinkan browser."))
              }
            >
              Fullscreen
            </button>
            {filter && (
              <button className="secondary-button" onClick={() => F("")}>
                Hapus cross-filter: {filter}
              </button>
            )}
          </div>
        </>
      )}
      {error && <p role="alert">{error}</p>}
      {configurationError && <p role="status">{configurationError}</p>}
      {data && (
        <>
          <p>
            {data.is_synthetic ? "DATA SINTETIS · " : ""}
            {data.filtered_rows} record setelah filter · revisi{" "}
            {data.revision_id}. Klik kategori untuk cross-filter.{" "}
            {data.groups_truncated
              ? "Grafik dibatasi 200 kelompok terbanyak."
              : ""}
          </p>
          {type === "kpi" ? (
            <div className="v2-kpis">
              {data.groups.slice(0, 8).map((g) => (
                <article key={g.name + g.group}>
                  <span>
                    {g.name} {g.group}
                  </span>
                  <strong>{g.value?.toLocaleString("id-ID") ?? "N/A"}</strong>
                </article>
              ))}
            </div>
          ) : [
              "geographic",
              "choropleth",
              "geographic_heatmap",
              "marker_map",
            ].includes(type) ? (
            <Suspense fallback={<p>Memuat peta...</p>}>
              <Map
                base={base}
                revision={revision}
                mode={type}
                filters={{
                  ...Object.fromEntries(
                    Object.entries(globalFilters).filter(
                      ([key]) => !["date_from", "date_to"].includes(key),
                    ),
                  ),
                  ...(filter ? { [dimension]: filter } : {}),
                }}
                dateFrom={globalFilters.date_from || dateFrom}
                dateTo={globalFilters.date_to || dateTo}
              />
            </Suspense>
          ) : ["table", "pivot"].includes(type) ? (
            <div className="v2-table">
              <table>
                <thead>
                  <tr>
                    {(type === "table"
                      ? data.columns
                      : [
                          "Dimensi",
                          ...[...new Set(data.groups.map((g) => g.group))].map(
                            (name) => name || "Nilai",
                          ),
                        ]
                    ).map((c) => (
                      <th key={c}>{c}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {type === "table"
                    ? data.preview.map((r, i) => (
                        <tr key={i}>
                          {data.columns.map((c) => (
                            <td key={c}>
                              {typeof r[c] === "object"
                                ? JSON.stringify(r[c])
                                : String(r[c] ?? "")}
                            </td>
                          ))}
                        </tr>
                      ))
                    : [...new Set(data.groups.map((g) => g.name))].map(
                        (name) => (
                          <tr key={name}>
                            <th scope="row">{name}</th>
                            {[...new Set(data.groups.map((g) => g.group))].map(
                              (group) => (
                                <td key={group}>
                                  {data.groups
                                    .find(
                                      (g) =>
                                        g.name === name && g.group === group,
                                    )
                                    ?.value?.toLocaleString("id-ID") ?? "—"}
                                </td>
                              ),
                            )}
                          </tr>
                        ),
                      )}
                </tbody>
              </table>
            </div>
          ) : (
            option && (
              <ReactECharts
                theme={
                  document.documentElement.dataset.theme === "dark"
                    ? "dark"
                    : undefined
                }
                option={{
                  ...withAppearance(option, xLabel, yLabel, tooltip),
                  legend: { show: legend, bottom: 0 },
                  color:
                    palette === "blue"
                      ? ["#3478c0", "#6db5d9", "#334b79", "#c190db"]
                      : palette === "contrast"
                        ? ["#d1565f", "#284f98", "#d1a62a", "#25886d"]
                        : ["#269c72", "#88bf65", "#397c83", "#e1ba52"],
                }}
                notMerge
                style={{ height: 470 }}
                onEvents={{
                  click: (event: { name?: string }) => {
                    if (
                      event.name &&
                      data.groups.some((g) => g.name === event.name)
                    )
                      if (
                        onCrossFilter &&
                        ["platform", "sentiment"].includes(dimension)
                      )
                        onCrossFilter(dimension, event.name);
                      else F(event.name);
                  },
                }}
              />
            )
          )}
        </>
      )}
    </section>
  );
}
