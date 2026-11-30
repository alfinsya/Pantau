import { useState } from "react";
import { api, ApiError } from "./api";

type Model = {
  id: string;
  name: string;
  base_url: string;
  model_id: string;
  enabled: boolean;
  has_api_key?: boolean;
  configuration?: Record<string, unknown>;
};

export function ModelConfiguration({
  model,
  models,
  onChanged,
}: {
  model: Model;
  models: Model[];
  onChanged: () => void;
}) {
  const [editing, Edit] = useState(false),
    [busy, Busy] = useState(false),
    [message, Message] = useState("");
  const [form, Form] = useState({
    name: model.name,
    base_url: model.base_url,
    model_id: model.model_id,
    api_key: "",
    enabled: model.enabled,
  });
  const [config, Config] = useState<Record<string, unknown>>(
    model.configuration ?? {},
  );
  async function save() {
    Busy(true);
    Message("");
    try {
      await api(`/v1/admin/ai-providers/${model.id}/configuration`, {
        method: "PUT",
        body: JSON.stringify({
          ...form,
          api_key: form.api_key || null,
          configuration: config,
        }),
      });
      Form({ ...form, api_key: "" });
      Edit(false);
      onChanged();
    } catch (error) {
      Message(
        error instanceof ApiError
          ? error.message
          : "Konfigurasi gagal disimpan.",
      );
    } finally {
      Busy(false);
    }
  }
  async function remove() {
    if (
      !window.confirm(
        `Hapus credential ${model.name} dan nonaktifkan model? Riwayat analisis tetap tersimpan.`,
      )
    )
      return;
    Busy(true);
    Message("");
    try {
      await api(`/v1/admin/ai-providers/${model.id}`, { method: "DELETE" });
      onChanged();
    } catch (error) {
      Message(
        error instanceof ApiError
          ? error.message
          : "Penghapusan credential gagal.",
      );
    } finally {
      Busy(false);
    }
  }
  return (
    <div>
      <div className="v2-actions">
        <button type="button" disabled={busy} onClick={() => Edit(!editing)}>
          {editing ? "Tutup konfigurasi" : "Edit konfigurasi model"}
        </button>
        <button type="button" disabled={busy} onClick={() => void remove()}>
          Hapus credential model
        </button>
      </div>
      {message && <p role="alert">{message}</p>}
      {editing && (
        <form
          onSubmit={(event) => {
            event.preventDefault();
            void save();
          }}
        >
          <h4>Konfigurasi {model.name}</h4>
          {(["name", "base_url", "model_id", "api_key"] as const).map((key) => (
            <label key={key}>
              {key === "api_key"
                ? "API key pengganti (kosong = pertahankan)"
                : `${key} model`}
              <input
                required={key !== "api_key"}
                type={key === "api_key" ? "password" : "text"}
                autoComplete="off"
                value={form[key]}
                onChange={(event) =>
                  Form({ ...form, [key]: event.target.value })
                }
              />
            </label>
          ))}
          <label>
            Deskripsi model
            <textarea
              maxLength={500}
              value={String(config.description ?? "")}
              onChange={(event) =>
                Config({ ...config, description: event.target.value })
              }
            />
          </label>
          <div className="v2-selectors">
            {(
              [
                ["temperature", 0.2, 0, 2, 0.1],
                ["top_p", 1, 0.01, 1, 0.01],
                ["max_tokens", 700, 64, 2000, 1],
                ["timeout", 30, 5, 30, 1],
                ["retries", 0, 0, 2, 1],
                ["context_window", 8192, 2048, 200000, 1],
              ] as [string, number, number, number, number][]
            ).map(([key, initial, min, max, step]) => (
              <label key={key}>
                {key}
                <input
                  type="number"
                  min={min}
                  max={max}
                  step={step}
                  required
                  value={Number(config[key] ?? initial)}
                  onChange={(event) =>
                    Config({ ...config, [key]: Number(event.target.value) })
                  }
                />
              </label>
            ))}
          </div>
          <label>
            <input
              type="checkbox"
              checked={form.enabled}
              onChange={(event) =>
                Form({ ...form, enabled: event.target.checked })
              }
            />
            Model aktif
          </label>
          <label>
            <input
              type="checkbox"
              checked={config.default === true}
              onChange={(event) =>
                Config({ ...config, default: event.target.checked })
              }
            />
            Model default
          </label>
          <fieldset>
            <legend>Fallback berurutan (maksimal dua)</legend>
            {[0, 1].map((index) => (
              <label key={index}>
                Fallback {index + 1}
                <select
                  value={((config.fallback_ids ?? []) as string[])[index] ?? ""}
                  onChange={(event) => {
                    const values = [
                      ...((config.fallback_ids ?? []) as string[]),
                    ];
                    values[index] = event.target.value;
                    Config({ ...config, fallback_ids: values.filter(Boolean) });
                  }}
                >
                  <option value="">Tanpa fallback</option>
                  {models
                    .filter(
                      (item) =>
                        item.id !== model.id &&
                        item.enabled &&
                        item.has_api_key !== false,
                    )
                    .map((item) => (
                      <option value={item.id} key={item.id}>
                        {item.name} · {item.model_id}
                      </option>
                    ))}
                </select>
              </label>
            ))}
          </fieldset>
          <button className="primary-button" disabled={busy}>
            Simpan konfigurasi model
          </button>
        </form>
      )}
    </div>
  );
}
