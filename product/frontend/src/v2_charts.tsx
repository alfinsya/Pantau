import ReactEChartsCore from "echarts-for-react/lib/core";
import * as echarts from "echarts/core";
import {
  LineChart,
  BarChart,
  PieChart,
  ScatterChart,
  BoxplotChart,
  HeatmapChart,
  CustomChart,
} from "echarts/charts";
import {
  GridComponent,
  TooltipComponent,
  LegendComponent,
  ToolboxComponent,
  DataZoomComponent,
  VisualMapComponent,
} from "echarts/components";
import { CanvasRenderer } from "echarts/renderers";
import type { EChartsCoreOption } from "echarts/core";
echarts.use([
  LineChart,
  BarChart,
  PieChart,
  ScatterChart,
  BoxplotChart,
  HeatmapChart,
  CustomChart,
  GridComponent,
  TooltipComponent,
  LegendComponent,
  ToolboxComponent,
  DataZoomComponent,
  VisualMapComponent,
  CanvasRenderer,
]);
export type Summary = {
  dataset_id: string;
  revision_id: string;
  checksum: string;
  is_synthetic: boolean;
  timezone: string;
  trend_truncated?: boolean;
  period_comparison?: {
    current_from: string;
    current_to: string;
    previous_from: string;
    previous_to: string;
    current_count: number;
    previous_count: number;
    growth_percent: number | null;
    limitation: string;
  } | null;
  counts: {
    total: number;
    positive: number;
    negative: number;
    neutral: number;
    unknown: number;
    engagement: number | null;
    net_sentiment_score: number | null;
  };
  groups: Record<string, { name: string | null; value: number }[]>;
  trend: {
    date: string;
    total: number;
    positive: number;
    negative: number;
    neutral: number;
  }[];
};
export function V2Chart({
  title,
  option,
}: {
  title: string;
  option: EChartsCoreOption;
}) {
  return (
    <section className="v2-card">
      <h3>{title}</h3>
      <ReactEChartsCore
        echarts={echarts}
        theme={
          document.documentElement.dataset.theme === "dark" ? "dark" : undefined
        }
        option={{
          animation: false,
          toolbox: {
            feature: {
              saveAsImage: { title: "Unduh PNG" },
              restore: { title: "Reset grafik" },
            },
          },
          grid: { left: 50, right: 20, top: 50, bottom: 70 },
          legend: { bottom: 0 },
          ...option,
          tooltip: {
            trigger: "axis",
            ...((option.tooltip ?? {}) as object),
            renderMode: "richText",
          },
        }}
        notMerge
        style={{ height: 280, width: "100%" }}
      />
    </section>
  );
}
export function DatasetCharts({
  summary,
  widgets = ["kpi", "trend", "sentiment", "platform", "topic", "entity"],
}: {
  summary: Summary;
  widgets?: string[];
}) {
  const c = summary.counts;
  return (
    <>
      {widgets.includes("kpi") && (
        <div className="v2-kpis">
          {[
            ["Record", c.total],
            ["Positif", c.positive],
            ["Negatif", c.negative],
            ["Netral", c.neutral],
            ["Belum terklasifikasi", c.unknown],
            ["Engagement", c.engagement],
            [
              "Growth volume 7 hari (%)",
              summary.period_comparison?.growth_percent ?? null,
            ],
            [
              "NSS",
              c.net_sentiment_score === null
                ? null
                : Number(c.net_sentiment_score.toFixed(1)),
            ],
          ].map(([k, v]) => {
            const mini = summary.trend.map((point) =>
              k === "Record"
                ? point.total
                : k === "Positif"
                  ? point.positive
                  : k === "Negatif"
                    ? point.negative
                    : k === "Netral"
                      ? point.neutral
                      : k === "Belum terklasifikasi"
                        ? point.total -
                          point.positive -
                          point.negative -
                          point.neutral
                        : k === "NSS"
                          ? point.positive + point.negative + point.neutral
                            ? ((point.positive - point.negative) /
                                (point.positive +
                                  point.negative +
                                  point.neutral)) *
                              100
                            : null
                          : null,
            );
            return (
              <div className="v2-card" key={String(k)}>
                <span>{k}</span>
                <strong>
                  {v === null
                    ? "N/A"
                    : new Intl.NumberFormat("id-ID").format(Number(v))}
                </strong>
                {mini.some((value) => value !== null) && (
                  <ReactEChartsCore
                    echarts={echarts}
                    option={{
                      animation: false,
                      grid: { left: 2, right: 2, top: 3, bottom: 3 },
                      xAxis: {
                        type: "category",
                        show: false,
                        data: summary.trend.map((point) => point.date),
                      },
                      yAxis: { type: "value", show: false },
                      tooltip: { trigger: "axis", renderMode: "richText" },
                      series: [
                        {
                          name: String(k),
                          type: "line",
                          showSymbol: false,
                          data: mini,
                          lineStyle: { color: "#269c72", width: 2 },
                        },
                      ],
                    }}
                    style={{ height: 38, width: "100%" }}
                  />
                )}
              </div>
            );
          })}
        </div>
      )}
      {widgets.includes("kpi") && summary.period_comparison && (
        <p>
          Growth volume tercatat: {summary.period_comparison.current_from}–
          {summary.period_comparison.current_to} (
          {summary.period_comparison.current_count.toLocaleString("id-ID")})
          dibandingkan {summary.period_comparison.previous_from}–
          {summary.period_comparison.previous_to} (
          {summary.period_comparison.previous_count.toLocaleString("id-ID")}).{" "}
          {summary.period_comparison.limitation}
        </p>
      )}
      {summary.trend_truncated && (
        <p>Grafik dibatasi pada 1.000 tanggal terakhir yang memiliki record.</p>
      )}
      <div className="v2-grid">
        {widgets
          .filter((w) => w !== "kpi" && w !== "table")
          .map((widget) =>
            widget === "trend" ? (
              summary.trend.length > 0 && (
                <V2Chart
                  key={widget}
                  title="Tren berdasarkan zona waktu proyek"
                  option={{
                    xAxis: {
                      type: "category",
                      data: summary.trend.map((r) => r.date),
                    },
                    yAxis: { type: "value", minInterval: 1 },
                    dataZoom: [{ type: "inside" }],
                    series: [
                      {
                        name: "Record",
                        type: "line",
                        data: summary.trend.map((r) => r.total),
                        areaStyle: { opacity: 0.1 },
                        itemStyle: { color: "#3b82f6" },
                      },
                      ...(["positive", "negative", "neutral"] as const).map(
                        (label, index) => ({
                          name: {
                            positive: "Positif",
                            negative: "Negatif",
                            neutral: "Netral",
                          }[label],
                          type: "line",
                          data: summary.trend.map((point) => point[label]),
                          itemStyle: {
                            color: ["#269c72", "#dc5263", "#dfab36"][index],
                          },
                        }),
                      ),
                    ],
                  }}
                />
              )
            ) : widget === "sentiment" ? (
              <V2Chart
                key={widget}
                title="Sentimen dari dataset"
                option={{
                  tooltip: { trigger: "item" },
                  series: [
                    {
                      type: "pie",
                      radius: ["45%", "70%"],
                      data: [
                        {
                          name: "Positif",
                          value: c.positive,
                          itemStyle: { color: "#10b981" },
                        },
                        {
                          name: "Negatif",
                          value: c.negative,
                          itemStyle: { color: "#ef4444" },
                        },
                        {
                          name: "Netral",
                          value: c.neutral,
                          itemStyle: { color: "#f59e0b" },
                        },
                        {
                          name: "Belum terklasifikasi",
                          value: c.unknown,
                          itemStyle: { color: "#94a3b8" },
                        },
                      ],
                    },
                  ],
                }}
              />
            ) : (
              summary.groups[widget] && (
                <V2Chart
                  key={widget}
                  title={`Distribusi ${widget}`}
                  option={{
                    xAxis: {
                      type: "category",
                      data: summary.groups[widget].map(
                        (x) => x.name ?? "Tidak tersedia",
                      ),
                      axisLabel: { rotate: 20 },
                    },
                    yAxis: { type: "value", minInterval: 1 },
                    series: [
                      {
                        name: "Record",
                        type: "bar",
                        data: summary.groups[widget].map((x) => x.value),
                        itemStyle: { color: "#3b82f6" },
                      },
                    ],
                  }}
                />
              )
            ),
          )}
      </div>
    </>
  );
}
