import { useEffect, useState } from "react";
import { api, ApiError } from "./api";
type Workflow = {
  id: string;
  name: string;
  kind: string;
  configuration: { enabled: boolean; [key: string]: unknown };
};
type Job = {
  id: string;
  resource_id: string;
  kind: string;
  status: string;
  error_code: string | null;
  result: unknown;
  created_at: string;
};
export function WorkflowStudio({
  project,
  dataset,
  revision,
  kind,
}: {
  project: string;
  dataset: string;
  revision: string;
  kind: "pipeline" | "report" | "alert";
}) {
  const [items, Items] = useState<Workflow[]>([]),
    [jobs, Jobs] = useState<Job[]>([]),
    [name, N] = useState(""),
    [interval, I] = useState(""),
    [steps, Steps] = useState('[{"operation":"remove_duplicates"}]'),
    [rule, R] = useState("metric_threshold"),
    [metric, M] = useState("negative"),
    [threshold, T] = useState(10),
    [latest, L] = useState(false),
    [email, Email] = useState(false),
    [keyword, K] = useState(""),
    [busy, B] = useState(false),
    [notice, Notice] = useState(""),
    [nonce, V] = useState(0);
  useEffect(() => {
    Items([]);
    Jobs([]);
    if (!project) return;
    const c = new AbortController();
    Promise.all([
      api<Workflow[]>(`/v1/projects/${project}/workflows`, {
        signal: c.signal,
      }),
      api<Job[]>(`/v1/projects/${project}/operations`, { signal: c.signal }),
    ])
      .then(([w, j]) => {
        const visible = w.filter(
          (w) => w.kind === kind && !["ml", "insight"].includes(String(w.configuration.task)),
        );
        Items(visible);
        Jobs(
          j.filter(
            (j) =>
              j.kind === kind &&
              visible.some((item) => item.id === j.resource_id),
          ),
        );
      })
      .catch((e) => {
        if (!c.signal.aborted)
          Notice(e instanceof ApiError ? e.message : "Gagal memuat workflow.");
      });
    return () => c.abort();
  }, [project, kind, nonce]);
  useEffect(() => {
    if (!jobs.some((j) => ["queued", "running", "retrying"].includes(j.status)))
      return;
    const t = setTimeout(() => V((v) => v + 1), 2500);
    return () => clearTimeout(t);
  }, [jobs]);
  async function action(fn: () => Promise<unknown>) {
    B(true);
    Notice("");
    try {
      await fn();
      V((v) => v + 1);
      Notice("Permintaan disimpan.");
    } catch (e) {
      Notice(
        e instanceof ApiError
          ? e.message
          : e instanceof SyntaxError
            ? "Langkah harus berupa JSON valid."
            : "Permintaan gagal.",
      );
    } finally {
      B(false);
    }
  }
  return (
    <>
      <section className="v2-card">
        <h2>
          {kind === "pipeline"
            ? "Data Pipelines"
            : kind === "report"
              ? "Reports"
              : "Monitoring Alerts"}
        </h2>
        <p>
          Eksekusi menggunakan worker dengan riwayat persisten. Dataset/revisi
          dipin; opsi revisi terbaru dicatat pada setiap hasil. Alert
          menghasilkan notifikasi pada riwayat aplikasi.
        </p>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void action(() =>
              api(`/v1/projects/${project}/workflows`, {
                method: "POST",
                body: JSON.stringify({
                  name,
                  kind,
                  dataset_id: dataset,
                  revision_id: revision,
                  interval_seconds: interval ? Number(interval) : null,
                  enabled: true,
                  steps: kind === "pipeline" ? JSON.parse(steps) : [],
                  rule,
                  metric,
                  threshold,
                  follow_latest: latest,
                  keyword: keyword || null,
                  notify_email: email,
                }),
              }),
            );
          }}
        >
          <label>
            Nama workflow
            <input
              value={name}
              onChange={(e) => N(e.target.value)}
              maxLength={100}
              required
            />
          </label>
          <label>
            Interval workflow (detik; kosong=manual)
            <input
              type="number"
              min={900}
              max={2592000}
              value={interval}
              onChange={(e) => I(e.target.value)}
            />
          </label>
          <label className="v2-checkbox">
            <input
              type="checkbox"
              checked={latest}
              onChange={(e) => L(e.target.checked)}
            />
            Gunakan revisi terbaru saat dieksekusi (hasil tetap mencatat
            revision/checksum)
          </label>
          {kind === "pipeline" && (
            <label>
              Langkah pipeline JSON
              <textarea
                rows={6}
                value={steps}
                onChange={(e) => Steps(e.target.value)}
              />
            </label>
          )}
          {kind === "alert" && (
            <>
              <label>
                Rule alert
                <select value={rule} onChange={(e) => R(e.target.value)}>
                  {[
                    "metric_threshold",
                    "negative_spike",
                    "keyword_spike",
                    "source_failure",
                    "data_freshness",
                    "training_failure",
                  ].map((r) => (
                    <option key={r}>{r}</option>
                  ))}
                </select>
              </label>
              <label>
                Metric
                <select value={metric} onChange={(e) => M(e.target.value)}>
                  {[
                    "total",
                    "positive",
                    "negative",
                    "neutral",
                    "unknown",
                    "engagement",
                  ].map((m) => (
                    <option key={m}>{m}</option>
                  ))}
                </select>
              </label>
              <label>
                Keyword alert (opsional)
                <input value={keyword} onChange={(e) => K(e.target.value)} />
              </label>
              <label>
                Threshold (&gt;=; spike dalam %, freshness dalam detik, failure
                jumlah pada 24 jam)
                <input
                  type="number"
                  min={0}
                  step="any"
                  value={threshold}
                  onChange={(e) => T(Number(e.target.value))}
                />
              </label>
            </>
          )}
          <label className="v2-checkbox">
            <input
              type="checkbox"
              checked={email}
              onChange={(e) => Email(e.target.checked)}
            />
            Kirim ringkasan ke email akun saya (memerlukan SMTP)
          </label>
          <button
            className="primary-button"
            disabled={busy || !project || !dataset || !revision}
          >
            Simpan workflow
          </button>
        </form>
        {notice && <p role="status">{notice}</p>}
      </section>
      <section className="v2-card">
        <h2>Workflow tersimpan</h2>
        {items.map((w) => (
          <article key={w.id}>
            <h3>{w.name}</h3>
            <p>
              {w.configuration.enabled ? "Aktif" : "Dijeda"} ·{" "}
              {w.configuration.interval_seconds
                ? `Setiap ${w.configuration.interval_seconds} detik`
                : "Manual"}
            </p>
            <div className="v2-actions">
              <button
                className="primary-button"
                disabled={busy || !w.configuration.enabled}
                onClick={() =>
                  void action(() =>
                    api(`/v1/projects/${project}/workflows/${w.id}/run`, {
                      method: "POST",
                    }),
                  )
                }
              >
                Jalankan workflow
              </button>
              <button
                className="secondary-button"
                disabled={busy}
                onClick={() =>
                  void action(() =>
                    api(`/v1/projects/${project}/workflows/${w.id}`, {
                      method: "PUT",
                      body: JSON.stringify({
                        ...Object.fromEntries(
                          Object.entries(w.configuration).filter(
                            ([key]) =>
                              key !== "next_due" && key !== "nlp_staging",
                          ),
                        ),
                        enabled: !w.configuration.enabled,
                      }),
                    }),
                  )
                }
              >
                {w.configuration.enabled
                  ? "Jeda workflow"
                  : "Aktifkan workflow"}
              </button>
              <button
                className="secondary-button"
                disabled={busy}
                onClick={() => {
                  if (window.confirm(`Hapus workflow ${w.name}?`))
                    void action(() =>
                      api(`/v1/projects/${project}/workflows/${w.id}`, {
                        method: "DELETE",
                      }),
                    );
                }}
              >
                Hapus workflow
              </button>
            </div>
            <details>
              <summary>Konfigurasi tersimpan</summary>
              <pre className="v2-json">
                {JSON.stringify(w.configuration, null, 2)}
              </pre>
            </details>
          </article>
        ))}
        {!items.length && <p>Belum ada workflow untuk proyek ini.</p>}
      </section>
      <section className="v2-card">
        <h2>Riwayat eksekusi</h2>
        {jobs.map((j) => (
          <article key={j.id}>
            <h3>
              {j.kind} · {j.status}
            </h3>
            <p>
              {new Date(j.created_at).toLocaleString("id-ID")}{" "}
              {j.error_code && `· ${j.error_code}`}
            </p>
            {j.result !== null && (
              <pre className="v2-json">{JSON.stringify(j.result, null, 2)}</pre>
            )}
            {j.kind === "report" && j.status === "succeeded" && (
              <div className="v2-actions">
                {["pdf", "csv", "xlsx", "json"].map((f) => (
                  <a
                    className="secondary-button"
                    key={f}
                    href={`/v1/projects/${project}/report-runs/${j.id}/export?format=${f}`}
                  >
                    Unduh {f.toUpperCase()}
                  </a>
                ))}
              </div>
            )}
            {["queued", "running", "retrying"].includes(j.status) && (
              <button
                className="secondary-button"
                disabled={busy}
                onClick={() =>
                  void action(() =>
                    api(`/v1/projects/${project}/operations/${j.id}/cancel`, {
                      method: "POST",
                    }),
                  )
                }
              >
                Batalkan workflow
              </button>
            )}
          </article>
        ))}
      </section>
    </>
  );
}
