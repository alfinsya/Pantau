import { useEffect, useState, type FormEvent } from "react";
import { Radar, LockKeyhole } from "lucide-react";
import { useNavigate } from "react-router-dom";
import { api, ApiError, type Identity } from "./api";
import { ErrorNotice } from "./ui";

export function AccountAccess({
  onLogin,
}: {
  onLogin: (identity: Identity) => void;
}) {
  const navigate = useNavigate(),
    [development, Development] = useState(false),
    [identifier, setIdentifier] = useState(""),
    [password, setPassword] = useState(""),
    [busy, setBusy] = useState(false),
    [error, setError] = useState<ApiError | null>(null),
    [message, setMessage] = useState(""),
    [recovery, setRecovery] = useState(false);
  useEffect(() => {
    const c = new AbortController();
    api<{ development_access: boolean }>("/v1/public/runtime", {
      signal: c.signal,
    })
      .then((r) => Development(r.development_access))
      .catch(() => Development(false));
    return () => c.abort();
  }, []);
  async function submit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (recovery) {
        const result = await api<{ message: string }>(
          "/v1/auth/forgot-password",
          {
            method: "POST",
            body: JSON.stringify({ email: identifier }),
          },
        );
        setMessage(result.message);
      } else {
        const identity = await api<Identity>("/v1/auth/login", {
          method: "POST",
          body: JSON.stringify({ identifier, password }),
        });
        setPassword("");
        onLogin(identity);
        navigate("/app/v2");
      }
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(false);
    }
  }
  return (
    <main className="login-page">
      <section className="login-story">
        <div className="brandmark">
          <Radar /> pantau.
        </div>
        <span className="eyebrow">DATA ANALYTICS & INTELLIGENCE</span>
        <h1>
          Turn Any Data
          <br />
          <em>Into Intelligence.</em>
        </h1>
        <p>
          Hubungkan data, tinjau hasil analisis, dan bangun pemahaman yang dapat
          ditelusuri.
        </p>
      </section>
      <section className="login-form-panel">
        <div className="login-form-card">
          <a href="/">Kembali ke beranda</a>
          <h2>{recovery ? "Pemulihan akun" : "Masuk ke Pantau"}</h2>
          <p>
            Akun disediakan oleh Admin. Pendaftaran publik tidak diaktifkan.
          </p>
          <form onSubmit={submit}>
            <label htmlFor="v2-identifier">
              {recovery ? "Email" : "Username atau email"}
            </label>
            <input
              id="v2-identifier"
              required
              type={recovery ? "email" : "text"}
              autoComplete="username"
              value={identifier}
              onChange={(e) => setIdentifier(e.target.value)}
              maxLength={254}
            />
            {!recovery && (
              <>
                <label htmlFor="v2-password">Password</label>
                <input
                  id="v2-password"
                  required
                  type="password"
                  autoComplete="current-password"
                  value={password}
                  maxLength={128}
                  onChange={(e) => setPassword(e.target.value)}
                />
              </>
            )}
            {error && <ErrorNotice error={error} />}
            {message && <p role="status">{message}</p>}
            <button className="primary-button login-submit" disabled={busy}>
              {busy
                ? "Memproses..."
                : recovery
                  ? "Minta pemulihan"
                  : "Masuk ke Pantau"}
            </button>
          </form>
          <div className="account-links">
            <button
              onClick={() => {
                setRecovery(!recovery);
                setError(null);
                setPassword("");
                setMessage("");
              }}
            >
              {recovery ? "Kembali ke login" : "Lupa password?"}
            </button>
            {development && <a href="/dev-login">Akses pengembang lokal</a>}
          </div>
          <p className="local-note">
            <LockKeyhole size={18} /> Lingkungan lokal; akses akun dan dataset
            memerlukan sesi.
          </p>
        </div>
      </section>
    </main>
  );
}

export function ResetPassword({ onChanged }: { onChanged: () => void }) {
  const navigate = useNavigate(),
    [token] = useState(() => {
      const token = window.location.hash.slice(1);
      window.history.replaceState(null, "", window.location.pathname);
      return token;
    }),
    [password, P] = useState(""),
    [confirm, C] = useState(""),
    [error, E] = useState<ApiError | null>(null),
    [busy, B] = useState(false);
  return (
    <main className="boot-state">
      <section className="panel" style={{ maxWidth: 500, width: "100%" }}>
        <h1>Reset password</h1>
        <p>
          Tautan berlaku satu kali selama 30 menit. Seluruh sesi akun dicabut
          setelah password berubah.
        </p>
        <form
          onSubmit={(e) => {
            e.preventDefault();
            B(true);
            E(null);
            api("/v1/auth/reset-password", {
              method: "POST",
              body: JSON.stringify({ token, password }),
            })
              .then(() => {
                P("");
                C("");
                onChanged();
                navigate("/login");
              })
              .catch((e) => E(e as ApiError))
              .finally(() => B(false));
          }}
        >
          <label>
            Password pemulihan
            <input
              type="password"
              autoComplete="new-password"
              minLength={14}
              maxLength={128}
              value={password}
              onChange={(e) => P(e.target.value)}
              required
            />
          </label>
          <label>
            Konfirmasi password pemulihan
            <input
              type="password"
              autoComplete="new-password"
              value={confirm}
              onChange={(e) => C(e.target.value)}
              required
            />
          </label>
          {error && <ErrorNotice error={error} />}
          <button
            className="primary-button"
            disabled={busy || password !== confirm || token.length < 40}
          >
            Simpan password pemulihan
          </button>
        </form>
        <a href="/login">Kembali ke login</a>
      </section>
    </main>
  );
}

export function ChangePassword({ onChanged }: { onChanged: () => void }) {
  const [current, C] = useState(""),
    [password, P] = useState(""),
    [confirm, S] = useState(""),
    [busy, B] = useState(false),
    [error, E] = useState<ApiError | null>(null);
  async function submit(e: FormEvent) {
    e.preventDefault();
    B(true);
    E(null);
    try {
      await api("/v1/auth/change-password", {
        method: "POST",
        body: JSON.stringify({
          current_password: current,
          new_password: password,
        }),
      });
      C("");
      P("");
      S("");
      onChanged();
    } catch (e) {
      E(e as ApiError);
    } finally {
      B(false);
    }
  }
  return (
    <main className="boot-state">
      <section className="panel" style={{ maxWidth: 500, width: "100%" }}>
        <h1>Ganti password</h1>
        <p>
          Password baru minimal 14 karakter. Semua sesi akan dicabut; masuk
          kembali setelah menyimpan.
        </p>
        <form onSubmit={submit}>
          <label htmlFor="password-current">Password saat ini</label>
          <input
            id="password-current"
            type="password"
            required
            autoComplete="current-password"
            value={current}
            onChange={(e) => C(e.target.value)}
          />
          <label htmlFor="password-new">Password baru</label>
          <input
            id="password-new"
            type="password"
            required
            minLength={14}
            maxLength={128}
            autoComplete="new-password"
            value={password}
            onChange={(e) => P(e.target.value)}
          />
          <label htmlFor="password-confirm">Ulangi password baru</label>
          <input
            id="password-confirm"
            type="password"
            required
            autoComplete="new-password"
            value={confirm}
            onChange={(e) => S(e.target.value)}
          />
          {error && <ErrorNotice error={error} />}
          <button
            className="primary-button"
            disabled={busy || password !== confirm || password.length < 14}
          >
            {busy ? "Menyimpan..." : "Simpan password baru"}
          </button>
        </form>
      </section>
    </main>
  );
}
