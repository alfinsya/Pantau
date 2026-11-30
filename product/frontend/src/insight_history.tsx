import { useEffect, useState } from "react";
import { api, ApiError } from "./api";

type SavedInsight = {
  id: string;
  name: string;
  created_at: string;
  configuration: {
    text: string;
    model: string;
    revision_id: string;
    is_synthetic: boolean;
  };
};
export function InsightHistory({
  project,
  revisionSignal,
}: {
  project: string;
  revisionSignal: string;
}) {
  const [page, Page] = useState(1),
    [items, Items] = useState<SavedInsight[]>([]),
    [error, Error] = useState("");
  useEffect(() => {
    Page(1);
    Items([]);
  }, [project]);
  useEffect(() => {
    if (!project) return;
    const controller = new AbortController();
    Error("");
    Items([]);
    api<SavedInsight[]>(`/v1/projects/${project}/insights?page=${page}`, {
      signal: controller.signal,
    })
      .then((data) => {
        if (!controller.signal.aborted) Items(data);
      })
      .catch((error) => {
        if (!controller.signal.aborted)
          Error(
            error instanceof ApiError
              ? error.message
              : "Riwayat insight gagal dimuat.",
          );
      });
    return () => controller.abort();
  }, [project, page, revisionSignal]);
  return (
    <section className="v2-card">
      <h2>Riwayat insight tersimpan</h2>
      {error && <p role="alert">{error}</p>}
      {items.map((item) => (
        <details key={item.id}>
          <summary>
            {item.name} · {new Date(item.created_at).toLocaleString("id-ID")} ·{" "}
            {item.configuration.model}
          </summary>
          <p>
            {item.configuration.is_synthetic
              ? "DATA SINTETIS"
              : "Data pengguna"}{" "}
            · revisi {item.configuration.revision_id}
          </p>
          <pre className="v2-insight">{item.configuration.text}</pre>
          <div className="v2-actions">
            <a
              href={`/v1/projects/${project}/insights/${item.id}/export?format=pdf`}
            >
              Unduh insight PDF
            </a>
            <a
              href={`/v1/projects/${project}/insights/${item.id}/export?format=json`}
            >
              Unduh insight JSON
            </a>
          </div>
        </details>
      ))}
      {!items.length && !error && <p>Belum ada insight pada halaman ini.</p>}
      <nav className="v2-actions" aria-label="Pagination insight">
        <button disabled={page === 1} onClick={() => Page(page - 1)}>
          Insight sebelumnya
        </button>
        <span>Halaman {page}</span>
        <button disabled={items.length < 20} onClick={() => Page(page + 1)}>
          Insight berikutnya
        </button>
      </nav>
    </section>
  );
}
