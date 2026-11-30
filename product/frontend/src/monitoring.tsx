import { useEffect, useState } from "react";
import { api, ApiError } from "./api";
type System = {
  api: { rss_bytes: number; cpu_seconds: number; cpu_percent_status: string };
  database: string;
  requests: Record<string, number>;
  requests_scope: string;
  workers: {
    service: string;
    instance: string;
    status: string;
    age_seconds: number;
    metrics: unknown;
  }[];
  smtp_configured: boolean;
};
export function SystemMonitoring({ usage = false }: { usage?: boolean }) {
  const [data, D] = useState<System | null>(null),
    [history, H] = useState<unknown>(null),
    [error, E] = useState("");
  useEffect(() => {
    const c = new AbortController();
    async function refresh() {
      try {
        if (usage) H(await api("/v1/admin/ai-usage", { signal: c.signal }));
        else D(await api<System>("/v1/admin/system", { signal: c.signal }));
        E("");
      } catch (e) {
        if (!c.signal.aborted)
          E(e instanceof ApiError ? e.message : "Monitoring tidak tersedia.");
      }
    }
    void refresh();
    const timer = setInterval(() => void refresh(), 10000);
    return () => {
      clearInterval(timer);
      c.abort();
    };
  }, [usage]);
  return (
    <section className="v2-card">
      <h2>
        {usage ? "AI Usage Monitoring" : "System Monitoring & Background Jobs"}
      </h2>
      <p>
        Pengukuran runtime aktual, diperbarui setiap sepuluh detik. Heartbeat
        kedaluwarsa dinyatakan unavailable; CPU persentase tidak diperkirakan
        dari angka acak.
      </p>
      {error && <p role="alert">{error}</p>}
      {data && (
        <>
          <div className="v2-kpis">
            <article>
              <span>API RSS</span>
              <strong>{(data.api.rss_bytes / 1048576).toFixed(1)} MB</strong>
            </article>
            <article>
              <span>CPU proses kumulatif</span>
              <strong>{data.api.cpu_seconds.toFixed(2)} s</strong>
            </article>
            <article>
              <span>Database</span>
              <strong>{data.database}</strong>
            </article>
            <article>
              <span>SMTP</span>
              <strong>
                {data.smtp_configured
                  ? "Configured (bukan bukti kirim)"
                  : "Not configured"}
              </strong>
            </article>
          </div>
          <p>
            {data.requests_scope} · CPU %: unavailable tanpa sampling window.
          </p>
          <div className="v2-table">
            <table>
              <thead>
                <tr>
                  <th>Status HTTP</th>
                  <th>Jumlah</th>
                </tr>
              </thead>
              <tbody>
                {Object.entries(data.requests).map(([code, n]) => (
                  <tr key={code}>
                    <td>{code}</td>
                    <td>{n}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <h3>Worker dan antrean</h3>
          {!data.workers.length && (
            <p>UNAVAILABLE — belum ada heartbeat worker.</p>
          )}
          {data.workers.map((w) => (
            <article key={w.service + w.instance}>
              <p>
                {w.service} · {w.status} · heartbeat {w.age_seconds.toFixed(1)}{" "}
                detik lalu
              </p>
              <pre className="v2-json">
                {JSON.stringify(w.metrics, null, 2)}
              </pre>
            </article>
          ))}
        </>
      )}
      {history !== null && (
        <pre className="v2-json">{JSON.stringify(history, null, 2)}</pre>
      )}
    </section>
  );
}
