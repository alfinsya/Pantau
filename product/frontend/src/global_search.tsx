import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";

type Result = {
  kind: string;
  id: string;
  name: string;
  workspace_id: string;
  project_id: string | null;
};
export function GlobalSearch({
  onSelect,
}: {
  onSelect: (value: Result) => void;
}) {
  const [query, Query] = useState(""),
    [items, Items] = useState<Result[]>([]),
    [error, Error] = useState(""),
    [busy, Busy] = useState(false),
    [truncated, Truncated] = useState(false),
    [open, Open] = useState(false);
  const container = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const controller = new AbortController();
    Items([]);
    Error("");
    Truncated(false);
    if (query.trim().length < 2) {
      Busy(false);
      return;
    }
    Busy(true);
    const timer = setTimeout(() => {
      api<{ items: Result[]; truncated: boolean }>(
        "/v1/search?q=" + encodeURIComponent(query.trim()),
        { signal: controller.signal },
      )
        .then((data) => {
          if (!controller.signal.aborted) {
            Items(data.items);
            Truncated(data.truncated);
          }
        })
        .catch((error) => {
          if (!controller.signal.aborted)
            Error(
              error instanceof ApiError ? error.message : "Pencarian gagal.",
            );
        })
        .finally(() => {
          if (!controller.signal.aborted) Busy(false);
        });
    }, 300);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query]);
  useEffect(() => {
    function close(event: PointerEvent) {
      if (!container.current?.contains(event.target as Node)) Open(false);
    }
    document.addEventListener("pointerdown", close);
    return () => document.removeEventListener("pointerdown", close);
  }, []);
  return (
    <div className="v2-global-search" ref={container}>
      <label className="sr-only" htmlFor="pantau-global-search">
        Pencarian global
      </label>
      <input
        id="pantau-global-search"
        placeholder="Cari proyek, dataset, dashboard…"
        value={query}
        onFocus={() => Open(true)}
        onKeyDown={(event) => {
          if (event.key === "Escape") Open(false);
        }}
        onChange={(event) => {
          Query(event.target.value);
          Open(true);
        }}
        aria-expanded={open}
        aria-controls="pantau-search-results"
      />
      {open && query.trim().length >= 2 && (
        <div className="v2-search-results" id="pantau-search-results">
          {busy && <p role="status">Mencari nama yang diizinkan...</p>}
          {error && <p role="alert">{error}</p>}
          {!busy && !error && !items.length && (
            <p>Tidak ada hasil yang boleh diakses.</p>
          )}
          {items.map((item) => (
            <button
              key={item.kind + item.id}
              onClick={() => {
                onSelect(item);
                Open(false);
                Query("");
              }}
            >
              <strong>{item.name}</strong>
              <small>{item.kind}</small>
            </button>
          ))}
          {truncated && (
            <p>Hasil dibatasi. Gunakan kata yang lebih spesifik.</p>
          )}
        </div>
      )}
    </div>
  );
}
