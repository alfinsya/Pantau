import { useEffect, useState } from "react";
import { api, ApiError } from "./api";
export function DatasetTools({
  base,
  name,
  revision,
  onSaved,
}: {
  base: string;
  name: string;
  revision: string;
  onSaved: () => void;
}) {
  const [newName, N] = useState(name),
    [confirm, C] = useState(""),
    [notice, M] = useState(""),
    [busy, B] = useState(false),
    [history, H] = useState<unknown>(null);
  useEffect(() => {
    N(name);
    C("");
    H(null);
    M("");
  }, [base, name]);
  async function act(fn: () => Promise<unknown>) {
    B(true);
    M("");
    try {
      await fn();
      M("Perubahan disimpan.");
      onSaved();
    } catch (e) {
      M(e instanceof ApiError ? e.message : "Permintaan gagal.");
    } finally {
      B(false);
    }
  }
  return (
    <section className="v2-card">
      <h2>Kelola dataset & lineage</h2>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          void act(() =>
            api(base, {
              method: "PUT",
              body: JSON.stringify({ name: newName }),
            }),
          );
        }}
      >
        <label>
          Nama dataset
          <input
            value={newName}
            onChange={(e) => N(e.target.value)}
            required
            maxLength={100}
          />
        </label>
        <div className="v2-actions">
          <button disabled={busy} className="secondary-button">
            Ganti nama dataset
          </button>
          <button
            type="button"
            disabled={busy}
            className="secondary-button"
            onClick={() =>
              void act(() =>
                api(base + "/duplicate?revision_id=" + revision, {
                  method: "POST",
                  body: JSON.stringify({ name: newName + " (salinan)" }),
                }),
              )
            }
          >
            Duplikat dataset
          </button>
        </div>
      </form>
      <div className="v2-actions">
        {["csv", "xlsx", "json"].map((fmt) => (
          <a
            className="secondary-button"
            key={fmt}
            href={base + "/download?format=" + fmt + "&revision_id=" + revision}
          >
            Unduh {fmt.toUpperCase()}
          </a>
        ))}
        <button
          disabled={busy}
          className="secondary-button"
          onClick={() => void act(async () => H(await api(base + "/lineage")))}
        >
          Lihat lineage
        </button>
      </div>
      <details>
        <summary>Hapus dari katalog</summary>
        <p>
          Revisi historis tetap disimpan. Ketik nama dataset untuk konfirmasi.
        </p>
        <input
          aria-label="Konfirmasi hapus dataset"
          value={confirm}
          onChange={(e) => C(e.target.value)}
        />
        <button
          className="secondary-button"
          disabled={busy || confirm !== name}
          onClick={() =>
            void act(() =>
              api(base + "?confirm_name=" + encodeURIComponent(confirm), {
                method: "DELETE",
              }),
            )
          }
        >
          Hapus dataset
        </button>
      </details>
      {notice && <p role="status">{notice}</p>}
      {history !== null && (
        <pre className="v2-json">{JSON.stringify(history, null, 2)}</pre>
      )}
    </section>
  );
}
