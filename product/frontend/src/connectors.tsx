import { useEffect, useState } from "react";
import { api, ApiError } from "./api";
type Connector = {
  id: string;
  name: string;
  kind: string;
  configuration: Record<string, unknown>;
  enabled: boolean;
};
type Source = {
  id: string;
  name: string;
  configuration: {
    connector_id: string;
    enabled: boolean;
    interval_seconds: number | null;
    keywords: string[];
    last_sync?: string;
    next_due?: string;
    dataset_id?: string;
  };
  version: number;
};
type Job = {
  id: string;
  kind: string;
  status: string;
  error_code: string | null;
  attempts: number;
  result: unknown;
  created_at: string;
};
export function SourceStudio({
  project,
  admin,
  global = false,
  onChanged,
  onOpenDataset,
}: {
  project: string;
  admin: boolean;
  global?: boolean;
  onChanged: () => void;
  onOpenDataset?: (id: string) => void;
}) {
  const [connectors, C] = useState<Connector[]>([]),
    [sources, S] = useState<Source[]>([]),
    [jobs, J] = useState<Job[]>([]),
    [notice, N] = useState(""),
    [busy, B] = useState(false),
    [version, V] = useState(0),
    [editing, Editing] = useState(""),
    [sourceLoading, SourceLoading] = useState(false),
    [sourceFailed, SourceFailed] = useState(false);
  const [name, Name] = useState(""),
    [kind, K] = useState("rest"),
    [config, Config] = useState(
      '{"url":"https://www.googleapis.com/youtube/v3/search","method":"GET","authentication":"api_key","api_key_header":"X-Goog-Api-Key","parameters":{"part":"snippet","type":"video","q":"Pantau","maxResults":50},"records_path":"items","next_cursor_path":"nextPageToken","cursor_parameter":"pageToken","mapping":{"external_id":"id.videoId","title":"snippet.title","text":"snippet.description","published_at":"snippet.publishedAt","author":"snippet.channelTitle"}}',
    ),
    [secret, Secret] = useState("{}"),
    [enabled, Enabled] = useState(false);
  const [connector, Select] = useState(""),
    [sourceName, SN] = useState(""),
    [keywords, Keywords] = useState(""),
    [interval, I] = useState("");
  const [template, Template] = useState({
      keyword: "",
      account_id: "",
      url: "",
      start_date: "",
      end_date: "",
      host: "",
      port: "",
      database: "",
      table: "",
    }),
    [templateNote, TemplateNote] = useState("");
  const [testPreview, TestPreview] = useState<unknown>(null);
  useEffect(() => {
    const c = new AbortController();
    api<Connector[]>(global ? "/v1/admin/connectors" : "/v1/connectors", {
      signal: c.signal,
    })
      .then(C)
      .catch((e) => {
        if (!c.signal.aborted)
          N(e instanceof ApiError ? e.message : "Gagal memuat connector.");
      });
    return () => c.abort();
  }, [global, version]);
  useEffect(() => {
    S([]);
    J([]);
    if (!project || global) { SourceLoading(false); return; }
    SourceLoading(true);
    SourceFailed(false);
    const c = new AbortController();
    Promise.all([
      api<Source[]>(`/v1/projects/${project}/connector-sources`, {
        signal: c.signal,
      }),
      api<Job[]>(`/v1/projects/${project}/operations`, { signal: c.signal }),
    ])
      .then(([s, j]) => {
        S(s);
        J(j);
        SourceLoading(false);
      })
      .catch((e) => {
        if (!c.signal.aborted) {
          SourceLoading(false);
          SourceFailed(true);
          N(e instanceof ApiError ? e.message : "Gagal memuat sumber.");
        }
      });
    return () => c.abort();
  }, [project, version, global]);
  useEffect(() => {
    if (!jobs.some((j) => ["queued", "running", "retrying"].includes(j.status)))
      return;
    const id = setTimeout(() => V((v) => v + 1), 3000);
    return () => clearTimeout(id);
  }, [jobs]);
  async function action(
    fn: () => Promise<unknown>,
    message = "Perubahan disimpan.",
  ) {
    B(true);
    N("");
    try {
      await fn();
      N(message);
      V((v) => v + 1);
      onChanged();
    } catch (e) {
      N(
        e instanceof ApiError
          ? e.message
          : e instanceof SyntaxError
            ? "Konfigurasi JSON tidak valid."
            : "Permintaan gagal.",
      );
    } finally {
      B(false);
    }
  }
  if (global && !admin) return <p role="alert">403 — Admin diperlukan.</p>;
  return (
    <>
      {notice && (
        <p role="status" className="v2-notice">
          {notice}
        </p>
      )}
      {global ? (
        <>
          <section className="v2-card">
            <h2>Connector global</h2>
            <p>
              Host harus diizinkan server melalui PANTAU_SOURCE_ALLOWED_HOSTS.
              Gunakan akun/API resmi dengan izin baca. Tes mengirim permintaan
              nyata; preview dibatasi dan credential direduksi oleh backend.
            </p>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void action(async () => {
                  await api(
                    "/v1/admin/connectors" + (editing ? "/" + editing : ""),
                    {
                      method: editing ? "PUT" : "POST",
                      body: JSON.stringify({
                        name,
                        kind,
                        configuration: JSON.parse(config),
                        credentials: JSON.parse(secret),
                        enabled,
                      }),
                    },
                  );
                  Secret("{}");
                  Editing("");
                });
              }}
            >
              <label>
                Nama connector
                <input
                  value={name}
                  onChange={(e) => Name(e.target.value)}
                  required
                  maxLength={100}
                />
              </label>
              <label>
                Jenis connector
                <select value={kind} onChange={(e) => K(e.target.value)}>
                  {[
                    "rest",
                    "rss",
                    "google_news",
                    "hacker_news",
                    "youtube",
                    "x",
                    "instagram",
                    "facebook",
                    "tiktok",
                    "threads",
                    "website",
                    "postgresql",
                    "mysql",
                    "mongodb",
                    "bigquery",
                  ].map((k) => (
                    <option key={k}>{k}</option>
                  ))}
                </select>
              </label>
              <details>
                <summary>Bangun konfigurasi dari template platform</summary>
                <p>
                  Template tidak mengirim request dan tidak mengisi credential.
                  Isi parameter yang relevan, lalu tinjau konfigurasi.
                </p>
                <div className="v2-selectors">
                  {(
                    [
                      "keyword",
                      "account_id",
                      "url",
                      "start_date",
                      "end_date",
                      "host",
                      "port",
                      "database",
                      "table",
                    ] as const
                  ).map((field) => (
                    <label key={field}>
                      Template {field}
                      <input
                        type={
                          field.endsWith("date")
                            ? "date"
                            : field === "port"
                              ? "number"
                              : "text"
                        }
                        value={template[field]}
                        onChange={(event) =>
                          Template({ ...template, [field]: event.target.value })
                        }
                      />
                    </label>
                  ))}
                </div>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() =>
                    void action(async () => {
                      const result = await api<{
                        configuration: Record<string, unknown>;
                        instructions: string;
                        documentation: string | null;
                      }>(`/v1/admin/connector-templates/${kind}`, {
                        method: "POST",
                        body: JSON.stringify({
                          ...template,
                          start_date: template.start_date || null,
                          end_date: template.end_date || null,
                          port: template.port ? Number(template.port) : null,
                        }),
                      });
                      Config(JSON.stringify(result.configuration, null, 2));
                      TemplateNote(
                        result.instructions +
                          (result.documentation
                            ? " Dokumentasi: " + result.documentation
                            : ""),
                      );
                      Enabled(false);
                    }, "Template dimuat; credential dan koneksi belum diverifikasi.")
                  }
                >
                  Terapkan template platform
                </button>
                {templateNote && <p>{templateNote}</p>}
              </details>
              <label>
                Konfigurasi sumber (JSON)
                <textarea
                  rows={10}
                  value={config}
                  onChange={(e) => Config(e.target.value)}
                />
              </label>
              <label>
                Credentials terenkripsi (JSON; kosong untuk mempertahankan saat
                edit)
                <textarea
                  rows={3}
                  value={secret}
                  onChange={(e) => Secret(e.target.value)}
                  autoComplete="off"
                  spellCheck={false}
                />
              </label>
              {kind === "website" && (
                <label className="v2-checkbox">
                  <input
                    type="checkbox"
                    checked={(() => {
                      try {
                        return (
                          JSON.parse(config).collection_permission_confirmed ===
                          true
                        );
                      } catch {
                        return false;
                      }
                    })()}
                    onChange={(event) => {
                      try {
                        Config(
                          JSON.stringify(
                            {
                              ...JSON.parse(config),
                              collection_permission_confirmed:
                                event.target.checked,
                            },
                            null,
                            2,
                          ),
                        );
                      } catch {
                        N(
                          "Perbaiki JSON konfigurasi sebelum mengonfirmasi izin.",
                        );
                      }
                    }}
                  />
                  Pemilik sumber mengizinkan pengumpulan satu halaman publik
                  ini. Robots.txt tetap wajib dipatuhi.
                </label>
              )}
              <label className="v2-checkbox">
                <input
                  type="checkbox"
                  checked={enabled}
                  onChange={(e) => Enabled(e.target.checked)}
                />
                Diaktifkan untuk proyek
              </label>
              <button className="primary-button" disabled={busy}>
                {editing ? "Simpan connector" : "Tambah connector"}
              </button>
              {editing && (
                <button
                  type="button"
                  className="secondary-button"
                  onClick={() => {
                    Editing("");
                    Secret("{}");
                  }}
                >
                  Batal edit
                </button>
              )}
            </form>
            <details>
              <summary>Panduan konfigurasi</summary>
              <p>
                REST: url HTTPS, method GET/POST, authentication
                none/api_key/bearer/basic/oauth2, parameters, body,
                records_path, mapping (kolom: path bertitik), next_cursor_path,
                cursor_parameter, timeout (1–30). Credentials: api_key, token,
                username/password, headers. OAuth memakai access token resmi
                yang diberikan operator; Pantau tidak melakukan bypass/refresh
                otomatis. RSS: URL feed resmi yang diizinkan. Google News RSS
                diblokir sesuai kebijakan sumber. Database: host, port,
                database, table; credential username/password. BigQuery:
                database=project, table=project.dataset.table dan
                credentials.service_account. Semua database dibaca tanpa
                perintah tulis dan dibatasi 50.000 record. Website: hanya satu
                URL publik yang diizinkan, tanpa login; konfirmasikan
                collection_permission_confirmed setelah meninjau hak
                pengumpulan. robots.txt dan jeda host dipatuhi. Throttle host
                berlaku per proses; operator perlu membatasi jumlah worker untuk
                host yang sama.
              </p>
            </details>
          </section>
          <section className="v2-card">
            <h2>Daftar connector</h2>
            {testPreview !== null && (
              <details open>
                <summary>
                  Preview koneksi terakhir · maksimal lima record
                </summary>
                <pre className="v2-json">
                  {JSON.stringify(testPreview, null, 2)}
                </pre>
              </details>
            )}
            {connectors.length === 0 && (
              <p>Belum ada connector dikonfigurasi.</p>
            )}
            {connectors.map((c) => (
              <article key={c.id}>
                <h3>
                  {c.name} · {c.kind}
                </h3>
                <p>
                  {c.enabled
                    ? "Enabled (belum berarti koneksi terverifikasi)"
                    : "Disabled"}
                </p>
                <div className="v2-actions">
                  <button
                    className="secondary-button"
                    disabled={busy}
                    onClick={() => {
                      Editing(c.id);
                      Name(c.name);
                      K(c.kind);
                      Config(JSON.stringify(c.configuration, null, 2));
                      Secret("{}");
                      Enabled(c.enabled);
                    }}
                  >
                    Edit connector
                  </button>
                  <button
                    className="secondary-button"
                    disabled={busy}
                    onClick={() =>
                      void action(async () => {
                        const r = await api<{
                          records_received: number;
                          columns: string[];
                          preview: unknown;
                        }>(`/v1/admin/connectors/${c.id}/test`, {
                          method: "POST",
                        });
                        TestPreview(r);
                        N(
                          `${r.records_received} record diterima; kolom ${r.columns.join(", ")}`,
                        );
                      }, "Tes koneksi menerima respons sumber; lihat schema melalui konfigurasi mapping.")
                    }
                  >
                    Tes koneksi
                  </button>
                  <button
                    className="secondary-button"
                    disabled={busy || !c.enabled}
                    onClick={() =>
                      void action(() =>
                        api(`/v1/admin/connectors/${c.id}`, {
                          method: "DELETE",
                        }),
                      )
                    }
                  >
                    Nonaktifkan connector
                  </button>
                </div>
              </article>
            ))}
          </section>
        </>
      ) : (
        <>
          <div className="source-overview" aria-label="Status sumber proyek">
            <div><span>Sumber proyek</span><strong>{sourceLoading ? "?" : !project || sourceFailed ? "?" : sources.length}</strong><small>Terdaftar di proyek ini</small></div>
            <div><span>Sumber aktif</span><strong>{sourceLoading ? "?" : !project || sourceFailed ? "?" : sources.filter(item => item.configuration.enabled).length}</strong><small>Status konfigurasi, bukan hasil koneksi</small></div>
            <div><span>Dalam antrean</span><strong>{sourceLoading ? "?" : !project || sourceFailed ? "?" : jobs.filter(item => ["queued", "running", "retrying"].includes(item.status)).length}</strong><small>Pekerjaan belum selesai</small></div>
          </div>
          <section className="v2-card v2-source-setup">
            <h2>Social Listening & Data Sources</h2>
            <p>Hubungkan sumber yang sudah diaktifkan Admin, lalu jalankan sinkronisasi. Untuk Hacker News, keyword pencarian diatur pada connector global; filter tambahan di bawah diterapkan pada record yang diterima. Hasil yang tersimpan menjadi dataset proyek dan dapat dipilih di Sentiment &amp; Mentions.</p>
            <form className="v2-source-form"
              onSubmit={(e) => {
                e.preventDefault();
                void action(() =>
                  api(`/v1/projects/${project}/connector-sources`, {
                    method: "POST",
                    body: JSON.stringify({
                      name: sourceName,
                      connector_id: connector,
                      keywords: keywords
                        .split(",")
                        .map((x) => x.trim())
                        .filter(Boolean),
                      interval_seconds: interval ? Number(interval) : null,
                      enabled: true,
                    }),
                  }),
                );
              }}
            >
              <label>
                Connector aktif
                <select
                  value={connector}
                  onChange={(e) => Select(e.target.value)}
                  required
                >
                  <option value="">Pilih connector</option>
                  {connectors.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name} · {c.kind}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Nama sumber proyek
                <input
                  value={sourceName}
                  onChange={(e) => SN(e.target.value)}
                  required
                  maxLength={100}
                  placeholder="Contoh: Monitoring brand"
                />
              </label>
              <label>
                Keyword filter (pisah koma, opsional)
                <input
                  value={keywords}
                  onChange={(e) => Keywords(e.target.value)}
                  placeholder="Contoh: nama brand, produk"
                />
              </label>
              <label>
                Interval sinkronisasi (detik; kosong=manual)
                <input
                  type="number"
                  min={900}
                  max={2592000}
                  value={interval}
                  onChange={(e) => I(e.target.value)}
                  placeholder="Kosongkan untuk sinkronisasi manual"
                />
              </label>
              <button
                disabled={busy || !project || !connector}
                className="primary-button"
              >
                Hubungkan sumber
              </button>
            </form>
            {!connectors.length && (
              <p>Admin perlu menambahkan dan mengaktifkan connector global.</p>
            )}
          </section>
          <section className="v2-card">
            <h2>Sumber terhubung</h2>
            {!sourceLoading && !sourceFailed && !sources.length && <p className="v2-empty-state">Belum ada sumber terhubung. Pilih connector dan hubungkan ke proyek untuk mulai mengumpulkan data.</p>}
            {sources.map((s) => (
              <article className="v2-source-item" key={s.id}>
                <h3>{s.name}</h3>
                <p>
                  {s.configuration.enabled ? "Aktif" : "Nonaktif"} ·{" "}
                  {s.configuration.interval_seconds
                    ? `Terjadwal setiap ${s.configuration.interval_seconds} detik`
                    : "Manual"}
                </p>
                <p>Sinkronisasi terakhir: {s.configuration.last_sync ? new Date(s.configuration.last_sync).toLocaleString("id-ID") : "Belum ada"}. Berikutnya: {s.configuration.next_due ? new Date(s.configuration.next_due).toLocaleString("id-ID") : "Belum dijadwalkan"}.</p>
                {s.configuration.keywords?.length > 0 && <p>Filter keyword: {s.configuration.keywords.join(", ")}</p>}
                {s.configuration.dataset_id && <button className="secondary-button" onClick={() => onOpenDataset?.(s.configuration.dataset_id!)}>Buka hasil di Sentiment &amp; Mentions</button>}
                <div className="v2-actions">
                  <button
                    className="primary-button"
                    disabled={busy || !s.configuration.enabled}
                    onClick={() =>
                      void action(
                        () =>
                          api(
                            `/v1/projects/${project}/connector-sources/${s.id}/sync`,
                            {
                              method: "POST",
                            },
                          ),
                        "Sinkronisasi masuk antrean worker.",
                      )
                    }
                  >
                    Sinkronisasi sekarang
                  </button>
                  <button
                    className="secondary-button"
                    disabled={busy}
                    onClick={() =>
                      void action(() =>
                        api(
                          `/v1/projects/${project}/connector-sources/${s.id}`,
                          {
                            method: "PUT",
                            body: JSON.stringify({
                              name: s.name,
                              connector_id: s.configuration.connector_id,
                              keywords: s.configuration.keywords ?? [],
                              interval_seconds:
                                s.configuration.interval_seconds,
                              enabled: !s.configuration.enabled,
                            }),
                          },
                        ),
                      )
                    }
                  >
                    {s.configuration.enabled
                      ? "Jeda sumber"
                      : "Aktifkan sumber"}
                  </button>
                </div>
              </article>
            ))}
          </section>
          <section className="v2-card">
            <h2>Riwayat sinkronisasi & pekerjaan</h2>
            {jobs.map((j) => (
              <article key={j.id}>
                <h3>
                  {j.kind} · {j.status}
                </h3>
                <p>
                  {new Date(j.created_at).toLocaleString("id-ID")} · percobaan{" "}
                  {j.attempts} {j.error_code && `· ${j.error_code}`}
                </p>
                {j.result !== null && (
                  <pre className="v2-json">
                    {JSON.stringify(j.result, null, 2)}
                  </pre>
                )}
                {["queued", "running", "retrying"].includes(j.status) && (
                  <button
                    className="secondary-button"
                    disabled={busy}
                    onClick={() =>
                      void action(() =>
                        api(
                          `/v1/projects/${project}/operations/${j.id}/cancel`,
                          { method: "POST" },
                        ),
                      )
                    }
                  >
                    Batalkan pekerjaan
                  </button>
                )}
              </article>
            ))}
            {!jobs.length && (
              <p>
                Belum ada pekerjaan. Sinkronisasi manual atau scheduler worker
                akan mencatat hasil di sini.
              </p>
            )}
          </section>
        </>
      )}
    </>
  );
}
