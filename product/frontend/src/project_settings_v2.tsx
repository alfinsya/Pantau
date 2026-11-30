import { useEffect, useState } from "react";
import { api, ApiError } from "./api";
import { ProjectAccessEditor } from "./project_access";
type Metadata = {
  project_type: string;
  description: string;
  business_objective: string;
  analysis_objective: string;
  keywords: string[];
  include_keywords: string[];
  exclude_keywords: string[];
  language: string;
  date_from: string | null;
  date_to: string | null;
  selected_sources: string[];
};
type Project = {
  id: string;
  name: string;
  timezone: string;
  version: number;
  settings: Partial<Metadata>;
};
const defaults: Metadata = {
  project_type: "Custom Analytics",
  description: "",
  business_objective: "",
  analysis_objective: "",
  keywords: [],
  include_keywords: [],
  exclude_keywords: [],
  language: "id",
  date_from: null,
  date_to: null,
  selected_sources: [],
};
export function ProjectSettingsEditor({
  project,
  workspace,
  role,
  onChanged,
}: {
  project: string;
  workspace: string;
  role: string;
  onChanged: () => void;
}) {
  const [p, P] = useState<Project | null>(null),
    [effectiveRole, EffectiveRole] = useState("viewer"),
    [settings, S] = useState(defaults),
    [archived, A] = useState<Project[]>([]),
    [connectors, C] = useState<{ id: string; name: string }[]>([]),
    [notice, N] = useState(""),
    [busy, B] = useState(false),
    [nonce, V] = useState(0),
    [member, Member] = useState(""),
    [memberRole, MR] = useState("viewer");
  useEffect(() => {
    P(null);
    EffectiveRole("viewer");
    if (!project) return;
    const c = new AbortController();
    api<Project>("/v1/projects/" + project, { signal: c.signal })
      .then((p) => {
        P(p);
        S({ ...defaults, ...p.settings });
      })
      .catch((e) => {
        if (!c.signal.aborted)
          N(e instanceof ApiError ? e.message : "Gagal memuat proyek.");
      });
    return () => c.abort();
  }, [project, nonce]);
  useEffect(() => {
    if (!workspace) return;
    const c = new AbortController();
    Promise.all([
      api<Project[]>(`/v1/projects?workspace_id=${workspace}&archived=true`, {
        signal: c.signal,
      }),
      api<{ id: string; name: string }[]>("/v1/connectors", {
        signal: c.signal,
      }),
    ])
      .then(([a, c]) => {
        A(a);
        C(c);
      })
      .catch((e) => {
        if (!c.signal.aborted)
          N(e instanceof ApiError ? e.message : "Gagal memuat katalog.");
      });
    return () => c.abort();
  }, [workspace, nonce]);
  async function action(fn: () => Promise<unknown>) {
    B(true);
    N("");
    try {
      await fn();
      V((v) => v + 1);
      onChanged();
      N("Perubahan proyek disimpan.");
    } catch (e) {
      N(e instanceof ApiError ? e.message : "Perubahan gagal.");
    } finally {
      B(false);
    }
  }
  return (
    <>
      <section className="v2-card">
        <h2>Pengaturan dan tujuan proyek</h2>
        {notice && <p role="status">{notice}</p>}
        {p ? (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void action(() =>
                api("/v1/projects/" + project, {
                  method: "PUT",
                  body: JSON.stringify({
                    name: p.name,
                    timezone: p.timezone,
                    expected_version: p.version,
                    settings,
                  }),
                }),
              );
            }}
          >
            <fieldset disabled={busy || effectiveRole === "viewer"}>
              <label>
                Nama proyek aktif
                <input
                  value={p.name}
                  onChange={(e) => P({ ...p, name: e.target.value })}
                  required
                  maxLength={100}
                />
              </label>
              <label>
                Timezone proyek aktif
                <input
                  value={p.timezone}
                  onChange={(e) => P({ ...p, timezone: e.target.value })}
                  required
                />
              </label>
              <label>
                Tipe proyek
                <select
                  value={settings.project_type}
                  onChange={(e) =>
                    S({ ...settings, project_type: e.target.value })
                  }
                >
                  {[
                    "Brand Monitoring",
                    "Political Analytics",
                    "Social Media Analytics",
                    "Business Analytics",
                    "Customer Analytics",
                    "Market Analytics",
                    "Financial Analytics",
                    "Predictive Analytics",
                    "Custom Analytics",
                  ].map((t) => (
                    <option key={t}>{t}</option>
                  ))}
                </select>
              </label>
              {(
                [
                  "description",
                  "business_objective",
                  "analysis_objective",
                ] as const
              ).map((k) => (
                <label key={k}>
                  {
                    {
                      description: "Deskripsi",
                      business_objective: "Tujuan bisnis",
                      analysis_objective: "Tujuan analisis",
                    }[k]
                  }
                  <textarea
                    value={settings[k]}
                    maxLength={2000}
                    onChange={(e) => S({ ...settings, [k]: e.target.value })}
                  />
                </label>
              ))}
              {(
                ["keywords", "include_keywords", "exclude_keywords"] as const
              ).map((k) => (
                <label key={k}>
                  {k} (pisah koma)
                  <input
                    value={settings[k].join(", ")}
                    onChange={(e) =>
                      S({
                        ...settings,
                        [k]: e.target.value.split(",").map((s) => s.trim()),
                      })
                    }
                  />
                </label>
              ))}
              <label>
                Bahasa proyek
                <select
                  value={settings.language}
                  onChange={(e) => S({ ...settings, language: e.target.value })}
                >
                  <option value="id">Indonesia</option>
                  <option value="en">English</option>
                  <option value="all">Semua</option>
                </select>
              </label>
              <div className="v2-selectors">
                <label>
                  Mulai periode proyek
                  <input
                    type="date"
                    value={settings.date_from ?? ""}
                    onChange={(e) =>
                      S({ ...settings, date_from: e.target.value || null })
                    }
                  />
                </label>
                <label>
                  Akhir periode proyek
                  <input
                    type="date"
                    value={settings.date_to ?? ""}
                    onChange={(e) =>
                      S({ ...settings, date_to: e.target.value || null })
                    }
                  />
                </label>
              </div>
              <h3>Connector proyek (membuat binding Data Sources manual)</h3>
              {connectors.map((c) => (
                <label className="v2-checkbox" key={c.id}>
                  <input
                    type="checkbox"
                    checked={settings.selected_sources.includes(c.id)}
                    onChange={(e) =>
                      S({
                        ...settings,
                        selected_sources: e.target.checked
                          ? [...settings.selected_sources, c.id]
                          : settings.selected_sources.filter(
                              (id) => id !== c.id,
                            ),
                      })
                    }
                  />
                  {c.name}
                </label>
              ))}
              <button className="primary-button">
                Simpan pengaturan proyek
              </button>
            </fieldset>
            {role === "owner" && (
              <button
                type="button"
                className="secondary-button"
                disabled={busy}
                onClick={() => {
                  if (
                    window.confirm(
                      `Arsipkan proyek ${p.name}? Semua data historis dipertahankan.`,
                    )
                  )
                    void action(() =>
                      api(
                        `/v1/projects/${project}?confirm_name=${encodeURIComponent(p.name)}`,
                        { method: "DELETE" },
                      ),
                    );
                }}
              >
                Arsipkan proyek
              </button>
            )}
          </form>
        ) : (
          <p>Pilih proyek untuk mengatur tujuan dan sumber.</p>
        )}
      </section>
      <ProjectAccessEditor project={project} workspace={workspace} onChanged={onChanged} onRoleChange={EffectiveRole} />
      {role === "owner" && (
        <>
          <section className="v2-card">
            <h2>Berbagi melalui membership workspace</h2>
            <p>
              Membership memberi akses awal ke proyek yang mewarisi workspace.
              Gunakan kontrol anggota proyek untuk membatasi proyek tertentu. Masukkan ID
              akun dari User Management; viewer hanya membaca, analyst dapat
              mengolah data.
            </p>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                void action(() =>
                  api(`/v1/workspaces/${workspace}/members`, {
                    method: "POST",
                    body: JSON.stringify({ subject: member, role: memberRole }),
                  }),
                );
              }}
            >
              <label>
                ID akun anggota
                <input
                  value={member}
                  onChange={(e) => Member(e.target.value)}
                  required
                />
              </label>
              <label>
                Permission workspace
                <select value={memberRole} onChange={(e) => MR(e.target.value)}>
                  <option value="viewer">Pembaca</option>
                  <option value="analyst">Analis</option>
                </select>
              </label>
              <button className="primary-button" disabled={busy || !workspace}>
                Bagikan workspace
              </button>
            </form>
          </section>
          <section className="v2-card">
            <h2>Proyek diarsipkan</h2>
            {archived.map((p) => (
              <article key={p.id}>
                <span>{p.name}</span>
                <button
                  className="secondary-button"
                  disabled={busy}
                  onClick={() =>
                    void action(() =>
                      api(`/v1/projects/${p.id}/restore`, { method: "POST" }),
                    )
                  }
                >
                  Pulihkan proyek
                </button>
              </article>
            ))}
            {!archived.length && <p>Tidak ada proyek diarsipkan.</p>}
          </section>
        </>
      )}
    </>
  );
}
