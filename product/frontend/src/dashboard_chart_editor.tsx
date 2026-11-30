import { chartTypes, type ChartSpec } from "./visualization_studio";
import { useEffect, useState } from "react";
import { api, ApiError } from "./api";

type BindingDataset = {
  id: string;
  name: string;
  revision_id: string;
  columns: string[];
};
type Revision = {
  id: string;
  version: number;
  columns: string[];
  row_count: number;
};
function DatasetBinding({
  project,
  datasets,
  spec,
  columns,
  change,
  onColumns,
}: {
  project: string;
  datasets: BindingDataset[];
  spec: ChartSpec;
  columns: string[];
  change: (value: Partial<ChartSpec>) => void;
  onColumns: (value: string[]) => void;
}) {
  const [revisions, Revisions] = useState<Revision[]>([]),
    [error, Error] = useState("");
  useEffect(() => {
    if (!spec.dataset_id) {
      Revisions([]);
      Error("");
      return;
    }
    const abort = new AbortController();
    Error("");
    const base = `/v1/projects/${project}/datasets/${spec.dataset_id}/revisions`;
    api<Revision[]>(base, { signal: abort.signal })
      .then(async (values) => {
        if (
          spec.revision_id &&
          !values.some((value) => value.id === spec.revision_id)
        )
          values = [
            ...values,
            await api<Revision>(base + "/" + spec.revision_id, {
              signal: abort.signal,
            }),
          ];
        if (!abort.signal.aborted) Revisions(values);
      })
      .catch((error) => {
        if (!abort.signal.aborted)
          Error(
            error instanceof ApiError
              ? error.message
              : "Revisi widget gagal dimuat.",
          );
      });
    return () => abort.abort();
  }, [project, spec.dataset_id, spec.revision_id]);
  const chosen =
    revisions.find((value) => value.id === spec.revision_id)?.columns ??
    columns;
  const columnsKey = JSON.stringify(spec.dataset_id ? chosen : columns);
  useEffect(() => {
    onColumns(JSON.parse(columnsKey));
  }, [columnsKey]);
  return (
    <div className="v2-selectors">
      <label>
        Dataset widget
        <select
          value={spec.dataset_id ?? ""}
          onChange={(event) => {
            const selected = datasets.find(
              (item) => item.id === event.target.value,
            );
            change({
              dataset_id: selected?.id,
              revision_id: selected?.revision_id,
              dimension: selected?.columns[0] ?? columns[0],
              metric: null,
              grouping: null,
            });
          }}
        >
          <option value="">Ikuti dataset dashboard</option>
          {datasets.map((item) => (
            <option key={item.id} value={item.id}>
              {item.name}
            </option>
          ))}
        </select>
      </label>
      {spec.dataset_id && (
        <label>
          Revisi terpin widget
          <select
            value={spec.revision_id ?? ""}
            onChange={(event) => {
              const chosen = revisions.find(
                (item) => item.id === event.target.value,
              );
              change({
                revision_id: event.target.value,
                dimension: chosen?.columns.includes(spec.dimension)
                  ? spec.dimension
                  : (chosen?.columns[0] ?? ""),
                metric: null,
                grouping: null,
              });
            }}
          >
            {revisions.map((item) => (
              <option value={item.id} key={item.id}>
                Revisi {item.version} · {item.row_count.toLocaleString("id-ID")}{" "}
                record
              </option>
            ))}
          </select>
        </label>
      )}
      {error && <p role="alert">{error}</p>}
    </div>
  );
}

export function DashboardChartEditor({
  columns,
  specs,
  widgets,
  onSpecs,
  onWidgets,
  project,
  datasets,
}: {
  columns: string[];
  specs: Record<string, ChartSpec>;
  widgets: string[];
  onSpecs: (value: Record<string, ChartSpec>) => void;
  onWidgets: (value: string[]) => void;
  project: string;
  datasets: BindingDataset[];
}) {
  const [bindingColumns, BindingColumns] = useState<Record<string, string[]>>(
    {},
  );
  const update = (id: string, value: Partial<ChartSpec>) =>
    onSpecs({ ...specs, [id]: { ...specs[id], ...value } });
  const select = (
    label: string,
    value: string,
    values: string[],
    change: (value: string) => void,
    optional = false,
  ) => (
    <label>
      {label}
      <select value={value} onChange={(event) => change(event.target.value)}>
        {optional && <option value="">Tidak ada</option>}
        {values.map((item) => (
          <option value={item} key={item}>
            {item}
          </option>
        ))}
      </select>
    </label>
  );
  return (
    <section>
      <h3>Widget grafik khusus</h3>
      <p>
        Setiap grafik terikat pada dataset dan revisi dashboard. Klik kategori
        platform/sentimen untuk menyaring widget lain.
      </p>
      <button
        type="button"
        disabled={!columns.length || widgets.length >= 24}
        onClick={() => {
          const id = "chart_" + crypto.randomUUID().replaceAll("-", "");
          onSpecs({
            ...specs,
            [id]: {
              type: "bar",
              title: "Grafik dataset",
              dimension: columns[0],
              aggregation: "count",
              palette: "green",
            },
          });
          onWidgets([...widgets, id]);
        }}
      >
        Tambah widget grafik
      </button>
      {Object.entries(specs)
        .filter(([id]) => widgets.includes(id))
        .map(([id, spec]) => (
          <details key={id}>
            <summary>
              {spec.title} · {spec.type}
            </summary>
            <label>
              Judul grafik
              <input
                maxLength={100}
                value={spec.title}
                onChange={(event) => update(id, { title: event.target.value })}
              />
            </label>
            <DatasetBinding
              project={project}
              datasets={datasets}
              spec={spec}
              columns={columns}
              change={(value) => update(id, value)}
              onColumns={(value) =>
                BindingColumns((previous) =>
                  JSON.stringify(previous[id]) === JSON.stringify(value)
                    ? previous
                    : { ...previous, [id]: value },
                )
              }
            />
            <div className="v2-selectors">
              {select("Jenis grafik", spec.type, chartTypes, (value) =>
                update(id, { type: value }),
              )}
              {select(
                "Dimensi grafik",
                spec.dimension,
                bindingColumns[id] ?? columns,
                (value) => update(id, { dimension: value }),
              )}
              {select(
                "Metric grafik",
                spec.metric ?? "",
                bindingColumns[id] ?? columns,
                (value) => update(id, { metric: value || null }),
                true,
              )}
              {select(
                "Grouping grafik",
                spec.grouping ?? "",
                bindingColumns[id] ?? columns,
                (value) => update(id, { grouping: value || null }),
                true,
              )}
              {select(
                "Agregasi grafik",
                spec.aggregation,
                ["count", "sum", "mean", "min", "max", "median", "unique"],
                (value) => update(id, { aggregation: value }),
              )}
              {select(
                "Palet grafik",
                spec.palette ?? "green",
                ["green", "blue", "contrast"],
                (value) => update(id, { palette: value }),
              )}
            </div>
            <div className="v2-selectors">
              <label>Label sumbu X<input maxLength={100} value={spec.x_axis_label ?? ""} onChange={(event) => update(id, { x_axis_label: event.target.value })} /></label>
              <label>Label sumbu Y<input maxLength={100} value={spec.y_axis_label ?? ""} onChange={(event) => update(id, { y_axis_label: event.target.value })} /></label>
              <label className="v2-checkbox"><input type="checkbox" checked={spec.show_legend !== false} onChange={(event) => update(id, { show_legend: event.target.checked })} />Tampilkan legenda grafik</label>
              <label className="v2-checkbox"><input type="checkbox" checked={spec.show_tooltip !== false} onChange={(event) => update(id, { show_tooltip: event.target.checked })} />Tampilkan tooltip grafik</label>
              <label className="v2-checkbox"><input type="checkbox" checked={spec.descending !== false} onChange={(event) => update(id, { descending: event.target.checked })} />Urutkan grafik terbesar dahulu</label>
            </div>
            <button
              type="button"
              onClick={() => {
                onWidgets(widgets.filter((widget) => widget !== id));
                onSpecs(
                  Object.fromEntries(
                    Object.entries(specs).filter(([key]) => key !== id),
                  ),
                );
              }}
            >
              Hapus widget {spec.title}
            </button>
          </details>
        ))}
    </section>
  );
}
