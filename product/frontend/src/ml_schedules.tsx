import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";

type Schedule = {
  id: string;
  name: string;
  kind: string;
  configuration: {
    task?: string;
    enabled: boolean;
    interval_seconds?: number;
    follow_latest?: boolean;
    next_due?: string;
    [key: string]: unknown;
  };
};
type Job = {
  id: string;
  resource_id: string;
  status: string;
  error_code?: string;
  result?: { training_run_id?: string; insight_id?: string; revision_id?: string };
};

export function MlSchedules({
  project,
  buildConfig,
  onQueued,
  task = "ml",
  disabled = false,
}: {
  project: string;
  buildConfig: () => Record<string, unknown>;
  onQueued: () => void;
  task?: "ml" | "insight";
  disabled?: boolean;
}) {
  const isInsight = task === "insight";
  const label = isInsight ? "AI Insight" : "ML";
  const heading = isInsight ? "Jadwal AI Insight" : "Jadwal training ML";
  const [items, Items] = useState<Schedule[]>([]),
    [jobs, Jobs] = useState<Job[]>([]);
  const [name, Name] = useState(""),
    [interval, Interval] = useState(86400),
    [latest, Latest] = useState(false);
  const [busy, Busy] = useState(false),
    [notice, Notice] = useState(""),
    [nonce, Refresh] = useState(0);
  const refreshRuns = useRef(onQueued),
    seenRuns = useRef(new Set<string>());
  refreshRuns.current = onQueued;
  useEffect(() => {
    const abort = new AbortController();
    Items([]);
    Jobs([]);
    if (!project) return;
    Promise.all([
      api<Schedule[]>(`/v1/projects/${project}/workflows`, {
        signal: abort.signal,
      }),
      api<Job[]>(`/v1/projects/${project}/operations`, {
        signal: abort.signal,
      }),
    ])
      .then(([resources, operations]) => {
        if (abort.signal.aborted) return;
        const schedules = resources.filter(
          (item) =>
            item.kind === (isInsight ? "report" : "pipeline") && item.configuration.task === task,
        );
        Items(schedules);
        Jobs(
          operations.filter((job) =>
            schedules.some((item) => item.id === job.resource_id),
          ),
        );
        for (const job of operations) {
          const id = isInsight ? job.result?.insight_id : job.result?.training_run_id;
          if (
            id &&
            !seenRuns.current.has(id) &&
            schedules.some((item) => item.id === job.resource_id)
          ) {
            seenRuns.current.add(id);
            refreshRuns.current();
          }
        }
      })
      .catch((error) => {
        if (!abort.signal.aborted)
          Notice(
            error instanceof ApiError ? error.message : "Jadwal gagal dimuat.",
          );
      });
    return () => abort.abort();
  }, [project, nonce, task, isInsight]);
  useEffect(() => {
    if (!items.some((item) => item.configuration.enabled) &&
        !jobs.some((job) => ["queued", "running", "retrying"].includes(job.status))) return;
    const timer = setTimeout(() => {
      Refresh((value) => value + 1);
    }, 10000);
    return () => clearTimeout(timer);
  }, [items, jobs]);
  async function action(fn: () => Promise<unknown>) {
    Busy(true);
    Notice("");
    try {
      await fn();
      Refresh((value) => value + 1);
      onQueued();
      Notice(
        isInsight ? "Jadwal insight disimpan. Hasil terverifikasi tersedia pada riwayat insight."
          : "Jadwal training disimpan. Status training tersedia pada riwayat eksperimen.",
      );
    } catch (error) {
      Notice(
        error instanceof ApiError
          ? error.message
          : error instanceof SyntaxError
            ? "Hyperparameter harus JSON valid."
            : "Operasi jadwal gagal.",
      );
    } finally {
      Busy(false);
    }
  }
  function body() {
    const ml = buildConfig();
    return {
      name,
      kind: isInsight ? "report" : "pipeline",
      task,
      dataset_id: ml.dataset_id,
      revision_id: ml.revision_id,
      ...(isInsight ? { provider_id: ml.provider_id } : { ml }),
      interval_seconds: interval,
      follow_latest: latest,
      enabled: true,
    };
  }
  function editable(item: Schedule) {
    return Object.fromEntries(
      Object.entries(item.configuration).filter(
        ([key]) => !["next_due", "nlp_staging"].includes(key),
      ),
    );
  }
  return (
    <section className="v2-card" aria-label={heading}>
      <h2>{heading}</h2>
      <p>
        {isInsight ? "Jadwal mengirim agregat revisi terpilih ke provider aktif. Model tidak mengubah dataset. Setiap hasil dipin ke revisi/checksum dan disimpan setelah validasi. Maksimal lima pekerjaan aktif per proyek."
        : <>Simpan konfigurasi dari formulir training di atas. Worker menjadwalkan
        eksperimen; metrik muncul setelah training selesai. Maksimal tiga
        training aktif per proyek dan satu per jadwal.</>}
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault();
          void action(() =>
            api(`/v1/projects/${project}/workflows`, {
              method: "POST",
              body: JSON.stringify(body()),
            }),
          );
        }}
      >
        <label>
          Nama jadwal {label}
          <input
            required
            maxLength={100}
            value={name}
            onChange={(event) => Name(event.target.value)}
          />
        </label>
        <label>
          {isInsight ? "Interval insight (detik)" : "Interval training (detik)"}
          <input
            type="number"
            required
            min={900}
            max={2592000}
            value={interval}
            onChange={(event) => Interval(Number(event.target.value))}
          />
        </label>
        <label className="v2-checkbox">
          <input
            type="checkbox"
            checked={latest}
            onChange={(event) => Latest(event.target.checked)}
          />
          {isInsight ? "Gunakan revisi terbaru setiap insight (hasil tetap mencatat revisi aktual)"
            : "Gunakan revisi terbaru setiap training (revisi aktual tetap dipin pada eksperimen)"}
        </label>
        <button className="primary-button" disabled={busy || !project || disabled}>
          Simpan jadwal {label}
        </button>
      </form>
      {notice && <p role="status">{notice}</p>}
      {items.map((item) => (
        <article key={item.id}>
          <h3>{item.name}</h3>
          <p>
            {item.configuration.enabled ? "Aktif" : "Dijeda"} · Setiap{" "}
            {item.configuration.interval_seconds} detik ·{" "}
            {item.configuration.follow_latest
              ? "Revisi terbaru"
              : "Revisi terpin"}
          </p>
          {item.configuration.next_due && (
            <p>
              Jadwal berikutnya:{" "}
              {new Date(item.configuration.next_due).toLocaleString("id-ID")}
            </p>
          )}
          <div className="v2-actions">
            <button
              disabled={busy || !item.configuration.enabled}
              onClick={() =>
                void action(() =>
                  api(`/v1/projects/${project}/workflows/${item.id}/run`, {
                    method: "POST",
                  }),
                )
              }
            >
              Jalankan jadwal {label}
            </button>
            <button
              disabled={busy}
              onClick={() =>
                void action(() =>
                  api(`/v1/projects/${project}/workflows/${item.id}`, {
                    method: "PUT",
                    body: JSON.stringify({
                      ...editable(item),
                      enabled: !item.configuration.enabled,
                    }),
                  }),
                )
              }
            >
              {item.configuration.enabled
                ? `Jeda jadwal ${label}`
                : `Aktifkan jadwal ${label}`}
            </button>
            <button
              disabled={busy}
              onClick={() => {
                if (
                  window.confirm(
                    "Ganti konfigurasi jadwal dengan formulir, nama dan interval saat ini?",
                  )
                )
                  void action(() =>
                    api(`/v1/projects/${project}/workflows/${item.id}`, {
                      method: "PUT",
                      body: JSON.stringify(body()),
                    }),
                  );
              }}
            >
              Perbarui jadwal dari formulir
            </button>
            <button
              disabled={busy}
              onClick={() => {
                if (
                  window.confirm(
                    `Arsipkan jadwal ${label} ini? Hasil sebelumnya dipertahankan.`,
                  )
                )
                  void action(() =>
                    api(`/v1/projects/${project}/workflows/${item.id}`, {
                      method: "DELETE",
                    }),
                  );
              }}
            >
              Hapus jadwal {label}
            </button>
          </div>
          <details>
            <summary>{isInsight ? "Konfigurasi insight terjadwal" : "Konfigurasi training terjadwal"}</summary>
            <pre className="v2-json">
              {JSON.stringify(isInsight ? {provider_id: item.configuration.provider_id, dataset_id: item.configuration.dataset_id, revision_id: item.configuration.revision_id} : item.configuration.ml, null, 2)}
            </pre>
          </details>
          {jobs
            .filter((job) => job.resource_id === item.id)
            .map((job) => (
              <p key={job.id}>
                Pemicu: {job.status}
                {job.error_code && ` · ${job.error_code}`}
                {job.result?.training_run_id &&
                  ` · Eksperimen ${job.result.training_run_id} · Revisi ${job.result.revision_id}`}
                {job.result?.insight_id && ` · Insight ${job.result.insight_id} · Revisi ${job.result.revision_id}`}
              </p>
            ))}
        </article>
      ))}
      {!items.length && <p>{isInsight ? "Belum ada jadwal insight pada proyek ini." : "Belum ada jadwal training pada proyek ini."}</p>}
    </section>
  );
}
