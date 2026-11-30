import { useEffect, useState, lazy, Suspense } from "react";
import { api, ApiError } from "./api";
const Chart = lazy(() =>
  import("./v2_charts").then((m) => ({ default: m.V2Chart })),
);
type Eda = {
  revision_id: string;
  is_synthetic: boolean;
  row_count: number;
  selected_column: string;
  columns: {
    column: string;
    type: string;
    missing: number;
    unique: number;
    mode: unknown;
  }[];
  statistics: Record<string, number> | null;
  completeness: number;
  histogram: { lower: number; upper: number; count: number }[];
  density: number[][];
  boxplot: number[] | null;
  outliers: number[];
  correlation_columns: string[];
  correlations: (number | null)[][];
  categories: { name: string; value: number }[];
  scatter: number[][];
};
export function EdaStudio({
  base,
  columns,
  revision,
}: {
  base: string;
  columns: string[];
  revision: string;
}) {
  const [column, C] = useState(""),
    [x, X] = useState(""),
    [y, Y] = useState("");
  const [data, D] = useState<Eda | null>(null),
    [error, E] = useState("");
  useEffect(() => {
    C("");
    X("");
    Y("");
  }, [base]);
  useEffect(() => {
    const abort = new AbortController();
    D(null);
    E("");
    const params = new URLSearchParams({ revision_id: revision });
    if (column) params.set("column", column);
    if (x) params.set("x", x);
    if (y) params.set("y", y);
    api<Eda>(base + "/eda?" + params, { signal: abort.signal })
      .then(D)
      .catch((e) => {
        if (!abort.signal.aborted)
          E(e instanceof ApiError ? e.message : "Gagal menghitung EDA.");
      });
    return () => abort.abort();
  }, [base, revision, column, x, y]);
  const selector = (
    label: string,
    value: string,
    change: (s: string) => void,
  ) => (
    <label>
      {label}
      <select value={value} onChange={(e) => change(e.target.value)}>
        <option value="">Otomatis / pilih kolom</option>
        {columns.map((c) => (
          <option key={c}>{c}</option>
        ))}
      </select>
    </label>
  );
  return (
    <>
      <section className="v2-card">
        <h2>Exploratory Data Analysis</h2>
        <div className="v2-selectors">
          {selector("Kolom EDA", column, C)}
          {selector("Scatter X", x, X)}
          {selector("Scatter Y", y, Y)}
        </div>
        {error && <p role="alert">{error}</p>}
        {!data && !error && (
          <p role="status">Menghitung dari revisi dataset...</p>
        )}
        {data && (
          <>
            <p>
              {data.row_count.toLocaleString("id-ID")} record · kelengkapan{" "}
              {(data.completeness * 100).toFixed(2)}% ·{" "}
              {data.is_synthetic ? "DATA SINTETIS" : "Data impor"}
            </p>
            <progress
              max={1}
              value={data.completeness}
              aria-label="Kelengkapan data"
            />
            <div className="v2-table">
              <table>
                <thead>
                  <tr>
                    <th>Kolom</th>
                    <th>Tipe terdeteksi</th>
                    <th>Kosong</th>
                    <th>Unik</th>
                    <th>Modus</th>
                  </tr>
                </thead>
                <tbody>
                  {data.columns.map((c) => (
                    <tr key={c.column}>
                      <td>{c.column}</td>
                      <td>{c.type}</td>
                      <td>{c.missing}</td>
                      <td>{c.unique}</td>
                      <td>{JSON.stringify(c.mode)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {data.statistics && (
              <dl className="v2-stats">
                {Object.entries(data.statistics).map(([k, v]) => (
                  <div key={k}>
                    <dt>{k}</dt>
                    <dd>{String(v ?? "N/A")}</dd>
                  </div>
                ))}
              </dl>
            )}
          </>
        )}
      </section>
      {data && (
        <Suspense fallback={<p>Memuat grafik...</p>}>
          <div className="v2-grid">
            <Chart
              title={"Distribusi: " + data.selected_column}
              option={{
                xAxis: {
                  type: "category",
                  data: data.histogram.map(
                    (b) =>
                      `${b.lower.toPrecision(3)}–${b.upper.toPrecision(3)}`,
                  ),
                },
                yAxis: { type: "value" },
                series: [
                  { type: "bar", data: data.histogram.map((b) => b.count) },
                ],
              }}
            />
            <Chart
              title="Boxplot · Tukey 1,5 IQR"
              option={{
                xAxis: { type: "category", data: [data.selected_column] },
                yAxis: { type: "value" },
                series: [
                  { type: "boxplot", data: data.boxplot ? [data.boxplot] : [] },
                  { type: "scatter", data: data.outliers.map((v) => [0, v]) },
                ],
              }}
            />
            <Chart
              title="Kepadatan distribusi (Gaussian KDE)"
              option={{
                xAxis: { type: "value" },
                yAxis: { type: "value" },
                series: [
                  {
                    type: "line",
                    showSymbol: false,
                    data: data.density,
                    areaStyle: { opacity: 0.2 },
                  },
                ],
              }}
            />
            {data.density.length > 0 && (
              <Chart
                title="Violin plot · Gaussian KDE"
                option={{
                  tooltip: { show: false },
                  xAxis: {
                    type: "value",
                    min: -0.6,
                    max: 0.6,
                    axisLabel: { show: false },
                    splitLine: { show: false },
                  },
                  yAxis: { type: "value", name: data.selected_column },
                  series: [
                    {
                      type: "custom",
                      data: [[0]],
                      renderItem: (
                        _params: unknown,
                        api: { coord: (value: number[]) => number[] },
                      ) => {
                        const maximum = Math.max(
                          ...data.density.map((point) => point[1]),
                        );
                        const left = data.density.map(([value, density]) =>
                          api.coord([(-0.45 * density) / maximum, value]),
                        );
                        const right = [...data.density]
                          .reverse()
                          .map(([value, density]) =>
                            api.coord([(0.45 * density) / maximum, value]),
                          );
                        return {
                          type: "polygon",
                          shape: { points: [...left, ...right] },
                          style: {
                            fill: "#269c7288",
                            stroke: "#269c72",
                            lineWidth: 2,
                          },
                        };
                      },
                    },
                  ],
                }}
              />
            )}
            <Chart
              title="Korelasi Pearson · minimal 3 pasangan"
              option={{
                xAxis: { type: "category", data: data.correlation_columns },
                yAxis: { type: "category", data: data.correlation_columns },
                visualMap: {
                  min: -1,
                  max: 1,
                  calculable: true,
                  orient: "horizontal",
                  bottom: 0,
                },
                series: [
                  {
                    type: "heatmap",
                    data: data.correlations.filter((v) => v[2] !== null),
                  },
                ],
              }}
            />
            <Chart
              title="Frekuensi kategori (30 terbanyak)"
              option={{
                xAxis: {
                  type: "category",
                  data: data.categories.map((c) => c.name),
                },
                yAxis: { type: "value" },
                series: [
                  { type: "bar", data: data.categories.map((c) => c.value) },
                ],
              }}
            />
            <Chart
              title="Scatter · maksimal 1.000 pasangan terdistribusi"
              option={{
                xAxis: { type: "value", name: x },
                yAxis: { type: "value", name: y },
                series: [{ type: "scatter", data: data.scatter }],
              }}
            />
          </div>
        </Suspense>
      )}
    </>
  );
}
export function PreparationStudio({
  base,
  revision,
  columns,
  onSaved,
}: {
  base: string;
  revision: string;
  columns: string[];
  onSaved: () => void;
}) {
  const [operation, O] = useState("fill_missing"),
    [column, C] = useState(columns[0] ?? ""),
    [value, V] = useState(""),
    [options, Opt] = useState("{}"),
    [steps, S] = useState<object[]>([]),
    [secondary, SD] = useState(""),
    [secondaryRevision, SR] = useState("");
  const [result, R] = useState<unknown>(null),
    [error, E] = useState(""),
    [busy, B] = useState(false);
  useEffect(() => {
    S([]);
    R(null);
    E("");
    C(columns[0] ?? "");
  }, [base, revision]);
  function add() {
    try {
      const parsed = JSON.parse(options);
      if (!parsed || Array.isArray(parsed) || typeof parsed !== "object")
        throw Error();
      S([
        ...steps,
        {
          operation,
          column: column || null,
          value: value || null,
          options: parsed,
        },
      ]);
      E("");
    } catch {
      E("Opsi harus berupa objek JSON valid.");
    }
  }
  async function execute(preview: boolean) {
    B(true);
    E("");
    try {
      const response = await api(
        base + "/prepare/" + (preview ? "preview" : "apply"),
        {
          method: "POST",
          body: JSON.stringify({
            revision_id: revision,
            steps,
            secondary_dataset_id: secondary || null,
            secondary_revision_id: secondaryRevision || null,
          }),
        },
      );
      R(response);
      if (!preview) onSaved();
    } catch (e) {
      E(e instanceof ApiError ? e.message : "Transformasi gagal.");
    } finally {
      B(false);
    }
  }
  return (
    <section className="v2-card">
      <h2>Pipeline transformasi</h2>
      <p>
        Tambahkan langkah, tinjau preview, lalu simpan sebagai revisi baru.
        Normalisasi pada studio ini untuk eksplorasi; ML melakukan fit
        preprocessing pada training split sendiri.
      </p>
      <div className="v2-selectors">
        <label>
          Langkah
          <select value={operation} onChange={(e) => O(e.target.value)}>
            {[
              "fill_missing",
              "replace",
              "cast",
              "filter",
              "sort",
              "drop_column",
              "calculate",
              "encode",
              "normalize",
              "standardize",
              "outlier",
              "date",
              "text",
              "aggregate",
              "join",
              "merge",
              "remove_duplicates",
              "drop_missing",
              "rename_column",
            ].map((o) => (
              <option key={o}>{o}</option>
            ))}
          </select>
        </label>
        <label>
          Kolom langkah
          <input
            list="preparation-columns"
            value={column}
            onChange={(e) => C(e.target.value)}
          />
          <datalist id="preparation-columns">
            {columns.map((c) => (
              <option key={c}>{c}</option>
            ))}
          </datalist>
        </label>
        <label>
          Nilai / ekspresi
          <input value={value} onChange={(e) => V(e.target.value)} />
        </label>
      </div>
      <label>
        Opsi langkah (JSON)
        <textarea value={options} onChange={(e) => Opt(e.target.value)} />
      </label>
      <details>
        <summary>Panduan opsi</summary>
        <p>
          fill_missing: method constant/mean/median/mode. filter: operator
          equals/contains/gt/gte/lt/lte. sort: numeric dan descending. encode:
          method ordinal/onehot. outlier: method clip/remove. date: method
          iso/year/month/day/hour/dayofweek. text: method strip/lower/upper.
          aggregate: method count/sum/mean/min/max/median dan metric. join: key
          dan how left/inner/outer. calculate: ekspresi aritmetika kolom,
          misalnya harga * jumlah; tanpa kode atau fungsi.
        </p>
        <label>
          Dataset kedua (ID)
          <input value={secondary} onChange={(e) => SD(e.target.value)} />
        </label>
        <label>
          Revisi dataset kedua (ID, opsional)
          <input
            value={secondaryRevision}
            onChange={(e) => SR(e.target.value)}
          />
        </label>
      </details>
      <button
        className="secondary-button"
        disabled={busy || steps.length >= 30}
        onClick={add}
      >
        Tambahkan langkah
      </button>
      <ol>
        {steps.map((s, i) => (
          <li key={i}>
            {JSON.stringify(s)}{" "}
            <button
              className="secondary-button"
              onClick={() => S(steps.filter((_, j) => j !== i))}
            >
              Hapus langkah {i + 1}
            </button>
          </li>
        ))}
      </ol>
      <div className="v2-actions">
        <button
          className="secondary-button"
          disabled={busy || !steps.length}
          onClick={() => void execute(true)}
        >
          Preview pipeline
        </button>
        <button
          className="primary-button"
          disabled={busy || !steps.length}
          onClick={() => void execute(false)}
        >
          Simpan hasil pipeline
        </button>
      </div>
      {error && <p role="alert">{error}</p>}
      {result !== null && (
        <pre className="v2-json">{JSON.stringify(result, null, 2)}</pre>
      )}
    </section>
  );
}
