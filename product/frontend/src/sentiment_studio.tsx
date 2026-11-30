import { useEffect, useState } from "react";
import { api, ApiError } from "./api";
type Records = {
  revision_id: string;
  total: number;
  items: { row_number: number; data: Record<string, unknown> }[];
};
export function SentimentStudio({
  base,
  revision,
  columns,
  writable,
  drill,
  onChanged,
}: {
  base: string;
  revision: string;
  columns: string[];
  writable: boolean;
  drill?: {label: string; sequence: number};
  onChanged: () => void;
}) {
  const [column, C] = useState("text"),
    [language, L] = useState("id"),
    [page, P] = useState(1),
    [query, Q] = useState(""),
    [label, S] = useState(""),
    [response, D] = useState<{ key: string; value: Records } | null>(null),
    [notice, N] = useState(""),
    [busy, B] = useState(false),
    [nonce, V] = useState(0),
    [review, Review] = useState<{
      row: number;
      entity: string;
      label: string;
      reason: string;
    } | null>(null);
  useEffect(() => {
    if (!drill?.sequence) return;
    S(drill.label);
    P(1);
    document.getElementById("mention-records")?.scrollIntoView({behavior: "smooth", block: "start"});
  }, [drill]);
  const recordKey = JSON.stringify([base, revision, page, query, label, nonce]);
  const data = response?.key === recordKey ? response.value : null;
  useEffect(() => {
    P(1);
    Q("");
    S("");
    Review(null);
  }, [base]);
  useEffect(() => {
    if (!base) return;
    const c = new AbortController();
    api<Records>(
      base +
        `/records?revision_id=${revision}&page=${page}&limit=20&search=${encodeURIComponent(query)}${label ? "&filter_column=sentiment&filter_value=" + label : ""}`,
      { signal: c.signal },
    )
      .then(value => { if (!c.signal.aborted) D({ key: recordKey, value }); })
      .catch((e) => {
        if (!c.signal.aborted)
          N(e instanceof ApiError ? e.message : "Gagal memuat mention.");
      });
    return () => c.abort();
  }, [base, revision, page, query, label, nonce, recordKey]);
  async function action(fn: () => Promise<unknown>, message: string) {
    if (!writable) { N("Akses baca: inference dan koreksi memerlukan izin analyst atau owner proyek."); return; }
    B(true);
    N("");
    try {
      await fn();
      N(message);
      V((v) => v + 1);
      onChanged();
    } catch (e) {
      N(e instanceof ApiError ? e.message : "Permintaan gagal.");
    } finally {
      B(false);
    }
  }
  const safeUrl = (value: unknown) => {
    try {
      if (typeof value !== "string") return null;
      const url = new URL(value);
      return ["https:", "http:"].includes(url.protocol) &&
        !url.username &&
        !url.password &&
        !/^(localhost|127\.|10\.|192\.168\.|169\.254\.|\[)/i.test(
          url.hostname,
        ) &&
        !url.hostname.endsWith(".local")
        ? url.href
        : null;
    } catch {
      return null;
    }
  };
  return (
    <>
      <section className="v2-card">
        <h2>Sentiment Analysis Engine</h2>
        {!writable && <p>Akses baca: inference dan koreksi memerlukan izin analyst atau owner proyek.</p>}
        <p>
          Inference lokal memakai model klasifikasi sentimen yang dipin.
          Probabilitas model belum dikalibrasi dan bukan akurasi. Label posting
          tidak disalin ke semua entitas; koreksi per entitas dilakukan
          eksplisit. Batch worker menyimpan revisi baru dan melanjutkan hingga
          selesai. Pantau progres dan batalkan melalui Data Pipelines.
        </p>
        <div className="v2-selectors">
          <label>
            Kolom teks sentimen
            <select value={column} onChange={(e) => C(e.target.value)}>
              {columns.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </label>
          <label>
            Bahasa model
            <select value={language} onChange={(e) => L(e.target.value)}>
              <option value="id">Indonesia</option>
              <option value="en">English</option>
            </select>
          </label>
        </div>
        <button
          className="primary-button"
          disabled={!writable || busy || !base || !columns.includes(column)}
          onClick={() =>
            void action(
              () =>
                api(base + "/sentiment-jobs", {
                  method: "POST",
                  body: JSON.stringify({
                    revision_id: revision,
                    column,
                    language,
                  }),
                }),
              "Inference masuk antrean. Buka Data Pipelines untuk melihat batch dan hasil revisi.",
            )
          }
        >
          Jalankan inference sentimen
        </button>
        {notice && <p role="status">{notice}</p>}
      </section>
      <section className="v2-card">
        <h2 id="mention-records" tabIndex={-1}>Mentions & sentiment table</h2>
        <div className="v2-selectors">
          <label>
            Cari konten mention
            <input
              value={query}
              onChange={(e) => {
                Q(e.target.value);
                P(1);
              }}
            />
          </label>
          <label>
            Label sentimen
            <select
              value={label}
              onChange={(e) => {
                S(e.target.value);
                P(1);
              }}
            >
              <option value="">Semua</option>
              {["positive", "negative", "neutral", "unknown"].map((s) => (
                <option key={s}>{s}</option>
              ))}
            </select>
          </label>
        </div>
        {data && (
          <>
            <p>
              {data.total} record setelah filter · halaman {page}. Label
              sintetis/import berbeda dari inference dan koreksi manual melalui
              kolom basis.
            </p>
            <div className="v2-table">
              <table>
                <thead>
                  <tr>
                    <th>Konten</th>
                    <th>Platform / tanggal</th>
                    <th>Engagement</th>
                    <th>Sentimen & provenance</th>
                    <th>Entitas</th>
                    <th>Sumber / aksi</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map(({ row_number, data: r }) => (
                    <tr key={row_number}>
                      <td>
                        {r.is_synthetic === true && (
                          <strong>DATA SINTETIS · </strong>
                        )}
                        {String(
                          r.text ?? r.content ?? r.title ?? "Tanpa teks",
                        ).slice(0, 2000)}
                        {Array.isArray(r.matched_keywords) && (
                          <p>Keyword: {r.matched_keywords.join(", ")}</p>
                        )}
                      </td>
                      <td>
                        {String(r.platform ?? "N/A")}
                        <br />
                        {String(r.published_at ?? "N/A")}
                      </td>
                      <td>{String(r.engagement ?? "N/A")}</td>
                      <td>
                        {String(r.sentiment ?? "unknown")}
                        <br />
                        {String(
                          r.sentiment_basis ?? "imported_label_not_inference",
                        )}
                        <details>
                          <summary>Provenance inference</summary>
                          <pre className="v2-json">
                            {JSON.stringify(
                              r.sentiment_inference ??
                                r.sentiment_review ??
                                null,
                              null,
                              2,
                            )}
                          </pre>
                        </details>
                      </td>
                      <td>
                        {String(r.entity ?? "")}
                        <pre className="v2-json">
                          {JSON.stringify(r.entity_sentiment ?? null, null, 2)}
                        </pre>
                      </td>
                      <td>
                        {safeUrl(r.original_url) && (
                          <a
                            href={safeUrl(r.original_url)!}
                            target="_blank"
                            rel="noreferrer noopener"
                          >
                            Buka posting asli
                          </a>
                        )}
                        <button
                          className="secondary-button"
                          disabled={!writable || busy}
                          onClick={() =>
                            Review({
                              row: row_number,
                              entity: "",
                              label: String(r.sentiment ?? "unknown"),
                              reason: "",
                            })
                          }
                        >
                          Koreksi record {row_number}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="v2-actions">
              <button
                className="secondary-button"
                disabled={page === 1}
                onClick={() => P(page - 1)}
              >
                Mention sebelumnya
              </button>
              <button
                className="secondary-button"
                disabled={page * 20 >= data.total}
                onClick={() => P(page + 1)}
              >
                Mention berikutnya
              </button>
              <a
                className="secondary-button"
                href={base + "/download?format=csv&revision_id=" + revision}
              >
                Ekspor revisi CSV lengkap
              </a>
            </div>
          </>
        )}
      </section>
      {review && writable && (
        <section className="v2-card">
          <h2>Koreksi sentimen record {review.row}</h2>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void action(async () => {
                await api(base + "/sentiment-corrections", {
                  method: "POST",
                  body: JSON.stringify({
                    revision_id: revision,
                    row_number: review.row,
                    label: review.label,
                    entity: review.entity || null,
                    reason: review.reason,
                  }),
                });
                Review(null);
              }, "Koreksi disimpan sebagai revisi baru.");
            }}
          >
            <label>
              Label koreksi
              <select
                value={review.label}
                onChange={(e) => Review({ ...review, label: e.target.value })}
              >
                {["positive", "neutral", "negative", "unknown"].map((l) => (
                  <option key={l}>{l}</option>
                ))}
              </select>
            </label>
            <label>
              Entitas koreksi (kosong=seluruh teks)
              <input
                value={review.entity}
                onChange={(e) => Review({ ...review, entity: e.target.value })}
                maxLength={100}
              />
            </label>
            <label>
              Alasan koreksi
              <textarea
                value={review.reason}
                onChange={(e) => Review({ ...review, reason: e.target.value })}
                required
                minLength={3}
                maxLength={500}
              />
            </label>
            <button className="primary-button" disabled={busy}>
              Simpan koreksi sentimen
            </button>
            <button
              type="button"
              className="secondary-button"
              onClick={() => Review(null)}
            >
              Batal koreksi
            </button>
          </form>
        </section>
      )}
    </>
  );
}
