import { useEffect, useState } from "react";
import { api, ApiError } from "./api";
type Session = {
  fingerprint: string;
  created_at: string;
  expires_at: string;
  current: boolean;
};
export function AccountSessions() {
  const [sessions, S] = useState<Session[]>([]),
    [nonce, N] = useState(0),
    [error, E] = useState("");
  useEffect(() => {
    const c = new AbortController();
    api<Session[]>("/v1/auth/sessions", { signal: c.signal })
      .then(S)
      .catch((e) => {
        if (!c.signal.aborted)
          E(e instanceof ApiError ? e.message : "Gagal memuat sesi.");
      });
    return () => c.abort();
  }, [nonce]);
  return (
    <section className="v2-card">
      <h2>Sesi akun</h2>
      {error && <p role="alert">{error}</p>}
      {sessions.map((s) => (
        <article key={s.fingerprint}>
          <p>
            {s.current ? "Sesi saat ini" : "Sesi lain"} · dibuat{" "}
            {new Date(s.created_at).toLocaleString("id-ID")} · berakhir{" "}
            {new Date(s.expires_at).toLocaleString("id-ID")}
          </p>
          <button
            className="secondary-button"
            onClick={() =>
              void api("/v1/auth/sessions/" + s.fingerprint, {
                method: "DELETE",
              })
                .then(() => {
                  if (s.current) window.location.assign("/login");
                  else N((n) => n + 1);
                })
                .catch((e) =>
                  E(
                    e instanceof ApiError
                      ? e.message
                      : "Pencabutan sesi gagal.",
                  ),
                )
            }
          >
            Cabut sesi
          </button>
        </article>
      ))}
      {!sessions.length && !error && <p>Tidak ada sesi akun aktif.</p>}
    </section>
  );
}
