import { useState } from "react";
import { api, ApiError } from "./api";

type Experiment = {
  id: string;
  kind: string;
  status: string;
  result: { algorithm: string } | null;
};
type Comparison = {
  comparable_protocol: boolean;
  limitation: string;
  items: {
    run_id: string;
    algorithm: string;
    validation: string;
    is_synthetic: boolean;
    metrics: Record<string, unknown>;
  }[];
};
export function ModelComparison({
  project,
  runs,
}: {
  project: string;
  runs: Experiment[];
}) {
  const [selected, Select] = useState<string[]>([]),
    [data, Data] = useState<Comparison | null>(null),
    [error, Error] = useState(""),
    [busy, Busy] = useState(false);
  async function compare() {
    Busy(true);
    Error("");
    Data(null);
    try {
      Data(
        await api<Comparison>(`/v1/projects/${project}/ml-runs/compare`, {
          method: "POST",
          body: JSON.stringify({ run_ids: selected }),
        }),
      );
    } catch (error) {
      Error(error instanceof ApiError ? error.message : "Perbandingan gagal.");
    } finally {
      Busy(false);
    }
  }
  const metrics = [
    ...new Set(
      data?.items.flatMap((item) =>
        Object.keys(item.metrics).filter(
          (key) =>
            typeof item.metrics[key] === "number" || item.metrics[key] === null,
        ),
      ) ?? [],
    ),
  ];
  return (
    <section className="v2-card">
      <h2>Perbandingan eksperimen</h2>
      <p>
        Pilih dua hingga sepuluh eksperimen selesai. Metrik berasal dari hasil
        training tersimpan.
      </p>
      <fieldset>
        <legend>Eksperimen yang dibandingkan</legend>
        {runs
          .filter((run) => run.status === "succeeded")
          .map((run) => (
            <label key={run.id} className="v2-checkbox">
              <input
                type="checkbox"
                checked={selected.includes(run.id)}
                disabled={!selected.includes(run.id) && selected.length >= 10}
                onChange={(event) =>
                  Select(
                    event.target.checked
                      ? [...selected, run.id]
                      : selected.filter((id) => id !== run.id),
                  )
                }
              />
              {run.kind} · {run.result?.algorithm} · {run.id.slice(0, 8)}
            </label>
          ))}
      </fieldset>
      <button
        disabled={busy || selected.length < 2}
        onClick={() => void compare()}
      >
        Bandingkan model
      </button>
      {error && <p role="alert">{error}</p>}
      {data && (
        <>
          <p role="status">
            {data.comparable_protocol
              ? "Protokol input dan evaluasi sama."
              : "Protokol berbeda: angka tidak dapat dibandingkan sebagai pemeringkatan langsung."}{" "}
            {data.limitation}
          </p>
          <div className="v2-table">
            <table>
              <thead>
                <tr>
                  <th>Model</th>
                  <th>Evaluasi</th>
                  {metrics.map((key) => (
                    <th key={key}>{key}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data.items.map((item) => (
                  <tr key={item.run_id}>
                    <th scope="row">
                      {item.algorithm} · {item.run_id.slice(0, 8)}{" "}
                      {item.is_synthetic && "· SINTETIS"}
                    </th>
                    <td>{item.validation}</td>
                    {metrics.map((key) => (
                      <td key={key}>
                        {typeof item.metrics[key] === "number"
                          ? Number(item.metrics[key]).toLocaleString("id-ID", {
                              maximumFractionDigits: 5,
                            })
                          : "N/A"}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </section>
  );
}
