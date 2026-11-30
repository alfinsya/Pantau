import { useEffect, useState } from "react";
import { api, ApiError } from "./api";
type Model = { id: string; name: string; model_id: string };
type Chat = { id: string; name: string; revision_id: string };
type Analysis = {
  plan: string[];
  findings: {
    metric_ref: string;
    value: number;
    comparison_ref: string | null;
    comparison_value: number | null;
    operator: string;
  }[];
  recommendations: string[];
  model: string;
  generated_at: string;
  dashboard_id?: string;
  workflow_stages?: { stage: number; name: string; status: string }[];
  preparation_proposal?: {
    status: string;
    input_rows: number;
    output_rows: number;
    steps: unknown[];
    preview_columns: string[];
    output_revision_id?: string;
  };
  grounding: {
    is_synthetic: boolean;
    revision_id: string;
    checksum: string;
    tools_executed: string[];
  };
};
type Turn = { role: string; text?: string; analysis?: Analysis };
export function AnalystAssistant({
  project,
  dataset,
  revision,
  onRevisionChanged,
}: {
  project: string;
  dataset: string;
  revision: string;
  onRevisionChanged?: () => void;
}) {
  const [models, M] = useState<Model[]>([]),
    [model, Model] = useState(""),
    [chats, C] = useState<Chat[]>([]),
    [chat, Chat] = useState(""),
    [turns, T] = useState<Turn[]>([]),
    [question, Q] = useState(""),
    [build, Build] = useState(false),
    [notice, N] = useState(""),
    [busy, B] = useState(false),
    [nonce, V] = useState(0);
  const [chatVersion, Version] = useState(0);
  useEffect(() => {
    const abort = new AbortController();
    api<Model[]>("/v1/ai-models", { signal: abort.signal })
      .then(M)
      .catch((e) => {
        if (!abort.signal.aborted)
          N(e instanceof ApiError ? e.message : "Gagal memuat model.");
      });
    return () => abort.abort();
  }, []);
  useEffect(() => {
    Chat("");
    T([]);
    N("");
  }, [project]);
  useEffect(() => {
    if (!project) return;
    const c = new AbortController();
    api<Chat[]>(`/v1/projects/${project}/assistant/conversations`, {
      signal: c.signal,
    })
      .then(C)
      .catch((e) => {
        if (!c.signal.aborted)
          N(e instanceof ApiError ? e.message : "Gagal memuat riwayat.");
      });
    return () => c.abort();
  }, [project, nonce]);
  useEffect(() => {
    T([]);
    if (!chat) return;
    const c = new AbortController();
    api<{ version: number; configuration: { messages: Turn[] } }>(
      `/v1/projects/${project}/assistant/conversations/${chat}`,
      { signal: c.signal },
    )
      .then((r) => {
        T(r.configuration.messages);
        Version(r.version);
      })
      .catch((e) => {
        if (!c.signal.aborted)
          N(e instanceof ApiError ? e.message : "Gagal membuka percakapan.");
      });
    return () => c.abort();
  }, [project, chat, nonce]);
  async function send() {
    B(true);
    N("");
    try {
      let id = chat;
      if (!id) {
        const created = await api<{ id: string }>(
          `/v1/projects/${project}/assistant/conversations`,
          {
            method: "POST",
            body: JSON.stringify({
              title: question.slice(0, 100),
              dataset_id: dataset,
              revision_id: revision,
            }),
          },
        );
        id = created.id;
        Chat(id);
      }
      await api<Analysis>(
        `/v1/projects/${project}/assistant/conversations/${id}/messages`,
        {
          method: "POST",
          body: JSON.stringify({
            question,
            provider_id: model,
            build_dashboard: build,
          }),
        },
      );
      Q("");
      V((v) => v + 1);
      N(
        "Analisis disimpan; klaim numerik diverifikasi melalui referensi metrik backend.",
      );
    } catch (e) {
      N(e instanceof ApiError ? e.message : "Analisis gagal.");
    } finally {
      B(false);
    }
  }
  async function approve(index: number) {
    B(true);
    N("");
    try {
      await api(
        `/v1/projects/${project}/assistant/conversations/${chat}/preparation/apply`,
        {
          method: "POST",
          body: JSON.stringify({
            expected_version: chatVersion,
            message_index: index,
          }),
        },
      );
      V((value) => value + 1);
      onRevisionChanged?.();
      N(
        "Preparation disimpan sebagai revisi baru. Kirim instruksi lanjutan untuk menghitung ulang insight dan membuat dashboard pada hasil preparation.",
      );
    } catch (error) {
      N(
        error instanceof ApiError
          ? error.message
          : "Preparation gagal disimpan.",
      );
    } finally {
      B(false);
    }
  }
  return (
    <>
      <section className="v2-card">
        <h2>AI Data Analyst & Insight Builder</h2>
        <p>
          Pertanyaan, schema, dan agregat dataset dikirim ke model pilihan Anda.
          Raw posting dan credential tidak dikirim. Jangan masukkan informasi
          rahasia. Percakapan memin revisi saat dibuat; pilih Percakapan baru
          untuk dataset/revisi lain.
        </p>
        <div className="v2-selectors">
          <label>
            Percakapan
            <select value={chat} onChange={(e) => Chat(e.target.value)}>
              <option value="">Percakapan baru</option>
              {chats.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name} · {c.revision_id.slice(0, 8)}
                </option>
              ))}
            </select>
          </label>
          <label>
            Model analyst
            <select value={model} onChange={(e) => Model(e.target.value)}>
              <option value="">Pilih model aktif</option>
              {models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name} · {m.model_id}
                </option>
              ))}
            </select>
          </label>
        </div>
        {!models.length && (
          <p>NOT CONFIGURED — Admin perlu mengaktifkan AI provider.</p>
        )}
        <div className="v2-ai-suggestions" aria-label="Contoh pertanyaan">
          <span>Mulai dengan pertanyaan</span>
          {["Ringkas pola utama dalam dataset ini", "Apa anomali yang dapat diperiksa?", "Rekomendasikan visualisasi yang sesuai"].map((prompt) => (
            <button type="button" className="secondary-button" key={prompt} onClick={() => Q(prompt)}>{prompt}</button>
          ))}
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void send();
          }}
        >
          <label>
            Tujuan atau revisi analisis
            <textarea
              value={question}
              onChange={(e) => Q(e.target.value)}
              maxLength={2000}
              required
            />
          </label>
          <label className="v2-checkbox">
            <input
              type="checkbox"
              checked={build}
              onChange={(e) => Build(e.target.checked)}
            />
            Buat dashboard dari rekomendasi yang tervalidasi
          </label>
          <button
            className="primary-button"
            disabled={
              busy ||
              !question.trim() ||
              !model ||
              !project ||
              (!chat && (!dataset || !revision))
            }
          >
            {busy ? "Menghitung dan memvalidasi..." : "Jalankan analyst"}
          </button>
        </form>
        {notice && <p role="status">{notice}</p>}
      </section>
      <section className="v2-card">
        <h2>Riwayat percakapan</h2>
        {turns.map((turn, i) => (
          <article key={i} className="v2-chat-turn">
            {turn.role === "user" ? (
              <>
                <h3>Anda</h3>
                <p>{turn.text}</p>
              </>
            ) : (
              turn.analysis && (
                <>
                  <h3>Analisis · {turn.analysis.model}</h3>
                  <p>
                    {turn.analysis.grounding.is_synthetic
                      ? "DATA SINTETIS · "
                      : ""}
                    Revisi {turn.analysis.grounding.revision_id} ·{" "}
                    {new Date(turn.analysis.generated_at).toLocaleString(
                      "id-ID",
                    )}
                  </p>
                  <h4>Rencana</h4>
                  {turn.analysis.workflow_stages && (
                    <details>
                      <summary>Tahapan analyst dan hasil eksekusi</summary>
                      <ol>
                        {turn.analysis.workflow_stages.map((stage) => (
                          <li key={stage.stage}>
                            {stage.name}: {stage.status}
                          </li>
                        ))}
                      </ol>
                    </details>
                  )}
                  <ol>
                    {turn.analysis.plan.map((p, j) => (
                      <li key={j}>{p}</li>
                    ))}
                  </ol>
                  <h4>Temuan terverifikasi</h4>
                  <dl className="v2-stats">
                    {turn.analysis.findings.map((f, j) => (
                      <div key={j}>
                        <dt>{f.metric_ref}</dt>
                        <dd>
                          {f.value.toLocaleString("id-ID")}
                          {f.comparison_ref &&
                            ` ${f.operator} ${f.comparison_ref} (${f.comparison_value})`}
                        </dd>
                      </div>
                    ))}
                  </dl>
                  <h4>Saran kualitatif AI — perlu peninjauan</h4>
                  <ul>
                    {turn.analysis.recommendations.map((r, j) => (
                      <li key={j}>{r}</li>
                    ))}
                  </ul>
                  <p>
                    Tools aktual:{" "}
                    {turn.analysis.grounding.tools_executed.join(", ")}
                  </p>
                  {turn.analysis.preparation_proposal && (
                    <section aria-label="Usulan preparation analyst">
                      <h4>
                        Preparation —{" "}
                        {turn.analysis.preparation_proposal.status}
                      </h4>
                      <p>
                        Preview aktual:{" "}
                        {turn.analysis.preparation_proposal.input_rows} →{" "}
                        {turn.analysis.preparation_proposal.output_rows} record.
                        Kolom hasil:{" "}
                        {turn.analysis.preparation_proposal.preview_columns.join(
                          ", ",
                        )}
                      </p>
                      <pre className="v2-json">
                        {JSON.stringify(
                          turn.analysis.preparation_proposal.steps,
                          null,
                          2,
                        )}
                      </pre>
                      {turn.analysis.preparation_proposal.status ===
                        "awaiting_user_approval" && (
                        <button
                          disabled={busy || !chatVersion}
                          onClick={() => void approve(i)}
                        >
                          Setujui preparation dan buat revisi
                        </button>
                      )}
                      {turn.analysis.preparation_proposal
                        .output_revision_id && (
                        <p>
                          Revisi hasil:{" "}
                          {
                            turn.analysis.preparation_proposal
                              .output_revision_id
                          }
                        </p>
                      )}
                    </section>
                  )}
                  {turn.analysis.dashboard_id && (
                    <a href="/app/v2/dashboards">Buka Dashboard Builder</a>
                  )}
                </>
              )
            )}
          </article>
        ))}
        {!turns.length && <p>Belum ada pesan di percakapan ini.</p>}
      </section>
    </>
  );
}
