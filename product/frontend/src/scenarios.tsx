import { useEffect, useState, lazy, Suspense } from "react";
import { api, ApiError } from "./api";
const Chart = lazy(() =>
  import("./v2_charts").then((m) => ({ default: m.V2Chart })),
);
type Result = {
  is_synthetic: boolean;
  total_seats: number;
  uncommitted_seats: number;
  hypothetical_allocation: Record<string, number>;
  source_seats: Record<string, number>;
  sensitivity: {
    assumed_share_to_a: number;
    target_a: number;
    target_b: number;
  }[];
  limitations: string[];
  records: {
    institution_id: string;
    seats: number;
    source_assignment: string;
    scenario_assignment: string;
    verification_status: string;
  }[];
  revision_id: string;
};
export function ScenarioStudio({
  project,
  dataset,
  revision,
}: {
  project: string;
  dataset: string;
  revision: string;
}) {
  const [name, N] = useState("Skenario institusional hipotetis"),
    [share, S] = useState(0.5),
    [overrides, O] = useState("{}"),
    [result, R] = useState<Result | null>(null),
    [saved, Saved] = useState<
      { id: string; name: string; configuration: { computed: Result } }[]
    >([]),
    [error, E] = useState(""),
    [busy, B] = useState(false),
    [nonce, V] = useState(0);
  useEffect(() => {
    R(null);
    E("");
  }, [dataset, revision]);
  useEffect(() => {
    if (!project) return;
    const c = new AbortController();
    api<typeof saved>(`/v1/projects/${project}/scenarios`, { signal: c.signal })
      .then(Saved)
      .catch((e) => {
        if (!c.signal.aborted)
          E(e instanceof ApiError ? e.message : "Gagal memuat skenario.");
      });
    return () => c.abort();
  }, [project, nonce]);
  async function run(save: boolean) {
    B(true);
    E("");
    try {
      R(
        await api<Result>(
          `/v1/projects/${project}/scenarios${save ? "" : "/preview"}`,
          {
            method: "POST",
            body: JSON.stringify({
              name,
              dataset_id: dataset,
              revision_id: revision,
              uncommitted_share_to_a: share,
              assignments: JSON.parse(overrides),
            }),
          },
        ),
      );
      if (save) V((v) => v + 1);
    } catch (e) {
      E(e instanceof ApiError ? e.message : "Override harus objek JSON valid.");
    } finally {
      B(false);
    }
  }
  return (
    <>
      <section className="v2-card">
        <h2>Institutional Support & Scenario Analysis</h2>
        <p>
          Pilih dataset dengan institution_id, seats, dan entity (Kandidat A,
          Kandidat B, Uncommitted). Semua alokasi di sini adalah asumsi
          pengguna, bukan prediksi hasil pemilihan.
        </p>
        <label>
          Nama skenario
          <input
            value={name}
            onChange={(e) => N(e.target.value)}
            maxLength={100}
          />
        </label>
        <label>
          Porsi uncommitted hipotetis ke Kandidat A: {(share * 100).toFixed(0)}%
          <input
            aria-label="Porsi skenario"
            type="range"
            min={0}
            max={1}
            step={0.01}
            value={share}
            onChange={(e) => S(Number(e.target.value))}
          />
        </label>
        <label>
          Override institusi (JSON: institution_id ke target)
          <textarea value={overrides} onChange={(e) => O(e.target.value)} />
        </label>
        <div className="v2-actions">
          <button
            className="secondary-button"
            disabled={busy || !dataset}
            onClick={() => void run(false)}
          >
            Hitung preview skenario
          </button>
          <button
            className="primary-button"
            disabled={busy || !dataset}
            onClick={() => void run(true)}
          >
            Simpan skenario
          </button>
        </div>
        {error && <p role="alert">{error}</p>}
      </section>
      {result && (
        <section className="v2-card">
          <h2>Hasil asumsi hipotetis</h2>
          <p>
            {result.is_synthetic ? "DATA SINTETIS · " : ""}Revisi{" "}
            {result.revision_id} · total kursi {result.total_seats}, uncommitted{" "}
            {result.uncommitted_seats}
          </p>
          <Suspense fallback={<p>Memuat grafik...</p>}>
            <Chart
              title="Alokasi hipotetis setelah asumsi pengguna"
              option={{
                series: [
                  {
                    type: "pie",
                    data: Object.entries(result.hypothetical_allocation).map(
                      ([name, value]) => ({ name, value }),
                    ),
                  },
                ],
              }}
            />
            <Chart
              title="Sensitivity analysis (aritmetika kursi, bukan probabilitas)"
              option={{
                xAxis: {
                  type: "category",
                  data: result.sensitivity.map(
                    (s) => `${Math.round(s.assumed_share_to_a * 100)}%`,
                  ),
                },
                yAxis: { type: "value" },
                series: [
                  {
                    name: "Kandidat A",
                    type: "line",
                    data: result.sensitivity.map((s) => s.target_a),
                  },
                  {
                    name: "Kandidat B",
                    type: "line",
                    data: result.sensitivity.map((s) => s.target_b),
                  },
                ],
              }}
            />
          </Suspense>
          <div className="v2-table">
            <table>
              <thead>
                <tr>
                  <th>Institusi hipotetis</th>
                  <th>Kursi</th>
                  <th>Status sumber</th>
                  <th>Asumsi skenario</th>
                  <th>Verifikasi (deklarasi sumber)</th>
                </tr>
              </thead>
              <tbody>
                {result.records.map((r) => (
                  <tr key={r.institution_id}>
                    <td>{r.institution_id}</td>
                    <td>{r.seats}</td>
                    <td>{r.source_assignment}</td>
                    <td>{r.scenario_assignment}</td>
                    <td>{r.verification_status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <ul>
            {result.limitations.map((l) => (
              <li key={l}>{l}</li>
            ))}
          </ul>
        </section>
      )}
      <section className="v2-card">
        <h2>Skenario tersimpan</h2>
        {saved.map((s) => (
          <button
            className="secondary-button"
            key={s.id}
            onClick={() => R(s.configuration.computed)}
          >
            {s.name}
          </button>
        ))}
      </section>
    </>
  );
}
