import { lazy, Suspense, useEffect, useState } from "react";
import { api, ApiError } from "./api";
const Chart = lazy(() =>
  import("./v2_charts").then((module) => ({ default: module.V2Chart })),
);
type Run = {
  id: string;
  status: string;
  error_code: string | null;
  revision_id: string;
  config: {
    forecast_metric?: string;
    forecast_filter?: Record<string, string>;
  };
  result: {
    algorithm: string;
    is_synthetic: boolean;
    metrics: Record<string, number | null>;
    interval_method?: string;
    history: { date: string; value: number }[];
    predictions: {
      date: string;
      value: number;
      lower?: number;
      upper?: number;
    }[];
    limitations: string[];
  } | null;
};
export function ForecastPanel({
  project,
  runIds,
}: {
  project: string;
  runIds: string[];
}) {
  const [runs, Runs] = useState<Run[]>([]),
    [error, Error] = useState(""),
    [nonce, Refresh] = useState(0);
  const ids = JSON.stringify(runIds);
  useEffect(() => {
    const abort = new AbortController();
    Error("");
    const selected = JSON.parse(ids) as string[];
    if (!selected.length) {
      Runs([]);
      return;
    }
    Promise.all(
      selected.map((id) =>
        api<Run>(`/v1/projects/${project}/ml-runs/${id}`, {
          signal: abort.signal,
        }),
      ),
    )
      .then((data) => {
        if (!abort.signal.aborted) Runs(data);
      })
      .catch((error) => {
        if (!abort.signal.aborted)
          Error(
            error instanceof ApiError
              ? error.message
              : "Forecast gagal dimuat.",
          );
      });
    return () => abort.abort();
  }, [project, ids, nonce]);
  useEffect(() => {
    if (!runs.some((run) => ["queued", "running"].includes(run.status))) return;
    const timer = setTimeout(() => Refresh((value) => value + 1), 3000);
    return () => clearTimeout(timer);
  }, [runs]);
  return (
    <section>
      <h2>Forecast dari eksperimen terpin</h2>
      <p>
        Prediksi seri waktu, bukan probabilitas kemenangan. Validitas di luar
        data sintetis belum dibuktikan.
      </p>
      {error && <p role="alert">{error}</p>}
      {!runs.length && !error && (
        <p>Pilih eksperimen forecast pada konfigurasi dashboard.</p>
      )}
      {runs.map((run) => (
        <article key={run.id}>
          <h3>
            {run.config.forecast_metric ?? "Volume record per hari"} ·{" "}
            {run.status}
          </h3>
          <p>Filter training: {JSON.stringify(run.config.forecast_filter ?? {})}</p>
          <p>
            Revisi training {run.revision_id}
            {run.error_code && " · " + run.error_code}
          </p>
          {run.status === "succeeded" && run.result && (
            <>
              <p>
                {run.result.algorithm} ·{" "}
                {run.result.is_synthetic ? "DATA SINTETIS" : "Data pengguna"}
              </p>
              <Suspense fallback={<p>Memuat forecast...</p>}>
                <Chart
                  title="Historis, prediksi, dan interval jika tersedia"
                  option={{
                    xAxis: {
                      type: "category",
                      data: [
                        ...run.result.history,
                        ...run.result.predictions,
                      ].map((point) => point.date),
                    },
                    yAxis: { type: "value" },
                    series: [
                      {
                        name: "Historis",
                        type: "line",
                        data: [
                          ...run.result.history.map((point) => point.value),
                          ...run.result.predictions.map(() => null),
                        ],
                      },
                      {
                        name: "Prediksi",
                        type: "line",
                        lineStyle: { type: "dashed" },
                        data: [
                          ...run.result.history.map(() => null),
                          ...run.result.predictions.map((point) => point.value),
                        ],
                      },
                      ...(["lower", "upper"] as const)
                        .filter((key) =>
                          run.result!.predictions.some(
                            (point) => point[key] !== undefined,
                          ),
                        )
                        .map((key) => ({
                          name:
                            key === "lower"
                              ? "Batas bawah 95%"
                              : "Batas atas 95%",
                          type: "line",
                          lineStyle: { type: "dotted" },
                          data: [
                            ...run.result!.history.map(() => null),
                            ...run.result!.predictions.map(
                              (point) => point[key] ?? null,
                            ),
                          ],
                        })),
                    ],
                  }}
                />
              </Suspense>
              <dl className="v2-stats">
                {Object.entries(run.result.metrics).map(([name, value]) => (
                  <div key={name}>
                    <dt>{name}</dt>
                    <dd>
                      {value === null
                        ? "N/A"
                        : value.toLocaleString("id-ID", {
                            maximumFractionDigits: 5,
                          })}
                    </dd>
                  </div>
                ))}
              </dl>
              <p>
                {run.result.interval_method ??
                  "Interval tidak tersedia pada eksperimen historis ini."}
              </p>
              <ul>
                {run.result.limitations.map((value) => (
                  <li key={value}>{value}</li>
                ))}
              </ul>
              <a href={`/v1/projects/${project}/ml-runs/${run.id}/export`}>
                Unduh forecast CSV
              </a>
            </>
          )}
        </article>
      ))}
    </section>
  );
}
