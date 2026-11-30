import { useEffect, useState, type FormEvent } from "react";
import ReactECharts from "echarts-for-react";
import { api, ApiError } from "./api";

type Metrics = { total: number; positive: number; negative: number; neutral: number; unknown: number;
  engagement: number | null; engagement_observed_rows: number; net_sentiment_score: number | null };
type Group = Metrics & { name: string; share_percent: number };
type Content = { row_number: number; text: string; platform: string | null; engagement: number | null; published_at: string | null };
type Result = { revision_id: string; checksum: string; is_synthetic: boolean; timezone: string;
  counts: Metrics; filtered_dataset_records: number; undated_records: number;
  period: { current_from: string; current_to: string; previous_from: string; previous_to: string; days_each: number } | null;
  comparison: { current: Metrics; previous: Metrics; mention_growth_percent: number | null; nss_change_percentage_points: number | null } | null;
  groups: Record<string, { items: Group[]; labelled_records: number; missing_or_unsupported_label_records: number; truncated: boolean }>;
  authors: { items: (Metrics & { author: string; platform: string | null; identity_field: string })[];
    labelled_records: number; missing_or_unsupported_label_records: number; truncated: boolean } | null;
  keywords: Record<string, Metrics>; hashtags: { name: string; records: number }[]; words: { name: string; records: number }[];
  trend: ({date: string} & Metrics)[]; top_positive: Content[]; top_negative: Content[]; limitations: string[];
};
const labels = ["positive", "negative", "neutral", "unknown"] as const;
const names = ["Positif", "Negatif", "Netral", "Unknown"];
const colors = ["#21815e", "#c34451", "#3976ae", "#7a8490"];
const number = (value: number | null) => value === null ? "Tidak tersedia" : value.toLocaleString("id-ID", { maximumFractionDigits: 2 });
const empty = { date_from: "", date_to: "", window_days: "7", keywords: "", platform: "", sentiment: "" };

function ContentTable({title, items}: {title: string; items: Content[]}) {
  return <section className="v2-card"><h3>{title}</h3><p>Diurutkan berdasarkan engagement non-negatif yang tersedia, lalu nomor record asli. Nilai kosong tidak dianggap nol.</p>
    <div className="v2-table"><table><thead><tr><th>Record</th><th>Konten</th><th>Platform</th><th>Waktu sumber</th><th>Engagement</th></tr></thead>
      <tbody>{items.map(item => <tr key={item.row_number}><td>{item.row_number}</td><td style={{whiteSpace: "pre-wrap", overflowWrap: "anywhere", minWidth: 220}}>{item.text || "Konten teks tidak tersedia"}</td><td>{item.platform || "Tidak tersedia"}</td><td>{item.published_at || "Tidak tersedia"}</td><td>{number(item.engagement)}</td></tr>)}</tbody></table></div>
    {!items.length && <p>Tidak ada record sesuai kategori ini.</p>}</section>;
}

export function SocialAnalytics({base, revision, columns, onSentiment}: {base: string; revision: string; columns: string[]; onSentiment?: (label: string) => void}) {
  const [draft, Draft] = useState(empty), [applied, Applied] = useState(empty);
  const [response, Response] = useState<{key: string; value?: Result; error?: string} | null>(null);
  const key = JSON.stringify([base, revision, applied]);
  const data = response?.key === key ? response.value : undefined;
  const error = response?.key === key ? response.error : undefined;
  useEffect(() => {
    const abort = new AbortController();
    const params = new URLSearchParams({revision_id: revision, window_days: applied.window_days, keywords: applied.keywords});
    for (const field of ["date_from", "date_to"] as const) if (applied[field]) params.set(field, applied[field]);
    const filters = Object.fromEntries(["platform", "sentiment"].filter(field => applied[field as keyof typeof empty]).map(field => [field, applied[field as keyof typeof empty]]));
    if (Object.keys(filters).length) params.set("filters", JSON.stringify(filters));
    api<Result>(base + "/social-analytics?" + params, {signal: abort.signal})
      .then(value => { if (!abort.signal.aborted) Response({key, value}); })
      .catch(cause => { if (!abort.signal.aborted) Response({key, error: cause instanceof ApiError ? cause.message : "Analisis percakapan gagal dimuat."}); });
    return () => abort.abort();
  }, [key, base, revision, applied]);
  function submit(event: FormEvent) { event.preventDefault(); Applied({...draft}); }
  const common = {tooltip: {trigger: "axis", renderMode: "richText"}, legend: {bottom: 0},
    aria: {enabled: true}, toolbox: {feature: {saveAsImage: {title: "Unduh PNG"}}}, color: colors, grid: {left: 65, right: 25, top: 25, bottom: 65}};
  function download() {
    if (!data) return;
    const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], {type: "application/json"}));
    const link = document.createElement("a"); link.href = url; link.download = "pantau-social-analytics.json"; link.click(); URL.revokeObjectURL(url);
  }
  return <section aria-label="Analisis percakapan dan perbandingan" className="v2-card">
    <h2>Analisis percakapan dan perbandingan</h2>
    <p>Bandingkan periode kalender dengan panjang sama. Default: tujuh hari sampai tanggal record terbaru. Share of voice hanya berasal dari record berlabel pada dataset, bukan seluruh percakapan platform.</p>
    <form onSubmit={submit}><div className="v2-selectors">
      <label>Tanggal mulai percakapan<input disabled={!columns.includes("published_at")} type="date" value={draft.date_from} max={draft.date_to || undefined} onChange={event => Draft({...draft, date_from: event.target.value})} /></label>
      <label>Tanggal akhir percakapan<input disabled={!columns.includes("published_at")} type="date" value={draft.date_to} min={draft.date_from || undefined} onChange={event => Draft({...draft, date_to: event.target.value})} /></label>
      <label>Hari perbandingan default<input type="number" min={1} max={90} required value={draft.window_days} onChange={event => Draft({...draft, window_days: event.target.value})} /></label>
      <label>Keyword percakapan<input maxLength={1000} value={draft.keywords} placeholder="Pisahkan dengan koma" onChange={event => Draft({...draft, keywords: event.target.value})} /></label>
      <label>Platform percakapan<input disabled={!columns.includes("platform")} value={draft.platform} onChange={event => Draft({...draft, platform: event.target.value})} placeholder="Semua platform" /></label>
      <label>Sentimen percakapan<select disabled={!columns.includes("sentiment")} value={draft.sentiment} onChange={event => Draft({...draft, sentiment: event.target.value})}><option value="">Semua</option>{labels.map((value, index) => <option key={value} value={value}>{names[index]}</option>)}</select></label>
    </div><button className="primary-button">Terapkan analisis percakapan</button></form>
    {error && <p role="alert">{error}</p>}{!data && !error && <p role="status">Menghitung dari revisi terpilih...</p>}
    {data && <>
      <p className="v2-provenance">{data.is_synthetic ? "DATA SINTETIS" : "DATA PENGGUNA"} · revisi {data.revision_id} · {data.timezone} · checksum {data.checksum.slice(0, 12)}</p>
      {data.period ? <p>Periode aktif: {data.period.current_from} – {data.period.current_to}; pembanding: {data.period.previous_from} – {data.period.previous_to} ({data.period.days_each} hari masing-masing).</p> : <p>Perbandingan waktu tidak tersedia: dataset tidak memiliki record bertanggal yang valid. Agregat tanpa periode ditampilkan terpisah.</p>}
      <p>{data.filtered_dataset_records} record setelah filter kategori; {data.undated_records} tanpa timestamp ber-offset. Engagement tersedia pada {data.counts.engagement_observed_rows} record periode aktif. Unknown dikeluarkan dari denominator NSS.</p>
      <div className="v2-kpis">{[["Record periode aktif", data.counts.total], ["Positif", data.counts.positive], ["Negatif", data.counts.negative], ["Netral", data.counts.neutral], ["Unknown", data.counts.unknown], ["Engagement tercatat", data.counts.engagement], ["Net Sentiment Score", data.counts.net_sentiment_score], ["Pertumbuhan record (%)", data.comparison?.mention_growth_percent ?? null]].map(([title, value]) => <article key={String(title)}><span>{title}</span><strong>{number(value as number | null)}</strong></article>)}</div>
      {data.comparison && <section className="v2-card"><h3>Perbandingan sentimen antarperiode</h3><ReactECharts option={{...common, xAxis: {type: "category", data: names}, yAxis: {type: "value", minInterval: 1}, series: [{name: "Periode aktif", type: "bar", data: labels.map(key => data.comparison!.current[key])}, {name: "Periode sebelumnya", type: "bar", data: labels.map(key => data.comparison!.previous[key])}]}} style={{height: 320}} notMerge />
        <p>Perubahan NSS: {number(data.comparison.nss_change_percentage_points)} poin persentase. Baseline nol menghasilkan pertumbuhan tidak tersedia.</p>
        <div className="v2-table"><table><thead><tr><th>Sentimen</th><th>Aktif</th><th>Sebelumnya</th></tr></thead><tbody>{labels.map((key, i) => <tr key={key}><th scope="row">{names[i]}</th><td>{data.comparison!.current[key]}</td><td>{data.comparison!.previous[key]}</td></tr>)}</tbody></table></div></section>}
      {data.trend.length > 0 && <section className="v2-card"><h3>Tren sentimen periode aktif</h3><ReactECharts option={{...common, xAxis: {type: "time"}, yAxis: {type: "value", minInterval: 1}, series: labels.map((key, i) => ({name: names[i], type: "line", showSymbol: true, data: data.trend.map(row => [row.date + "T00:00:00", row[key]])}))}} style={{height: 340}} notMerge onEvents={{click: (event: {seriesName?: string}) => { const index = names.indexOf(event.seriesName ?? ""); if (index >= 0 && index < 3 && columns.includes("sentiment")) onSentiment?.(labels[index]); }}} /><p>Hanya tanggal dengan record ditampilkan; kelengkapan pengambilan sumber tidak diketahui. Klik seri positif, negatif, atau netral untuk membuka record dengan label yang sama (seluruh tanggal pada revisi). Unknown dapat mencakup nilai kosong sehingga tidak tersedia sebagai drill-down label.</p></section>}
      {Object.entries(data.groups).map(([field, group]) => <section className="v2-card" key={field}><h3>{field === "entity" ? "Share of voice entitas" : `Sentimen per ${field}`}</h3>
        {field === "entity" && <p>Sentimen entitas hanya memakai assessment entity_sentiment eksplisit. Label posting tidak disalin; assessment kosong dihitung unknown.</p>}
        <p>{group.labelled_records} record berlabel; {group.missing_or_unsupported_label_records} label hilang/tidak didukung. Grafik menampilkan maksimal 20 kelompok; tabel maksimal 100. Share memakai seluruh record berlabel.{group.truncated ? " Tabel dibatasi 100 kelompok." : ""}</p>
        {group.items.length > 0 && <ReactECharts option={{...common, xAxis: {type: "category", data: group.items.slice(0, 20).map(row => row.name)}, yAxis: {type: "value", minInterval: 1}, dataZoom: [{type: "inside"}], series: labels.map((key, i) => ({name: names[i], type: "bar", stack: "total", data: group.items.slice(0, 20).map(row => row[key])}))}} style={{height: 350}} notMerge />}
        <div className="v2-table"><table><thead><tr><th>Label</th><th>Record</th><th>Positif</th><th>Negatif</th><th>Netral</th><th>Unknown</th><th>Share (%)</th><th>NSS</th></tr></thead><tbody>{group.items.map(row => <tr key={row.name}><th scope="row">{row.name}</th><td>{row.total}</td><td>{row.positive}</td><td>{row.negative}</td><td>{row.neutral}</td><td>{row.unknown}</td><td>{number(row.share_percent)}</td><td>{number(row.net_sentiment_score)}</td></tr>)}</tbody></table></div></section>)}
      {Object.keys(data.keywords).length > 0 && <section className="v2-card"><h3>Sentimen per keyword</h3><p>Pencocokan substring tanpa membedakan kapital; satu record dapat cocok dengan beberapa keyword.</p><div className="v2-table"><table><thead><tr><th>Keyword</th><th>Record</th><th>Positif</th><th>Negatif</th><th>Netral</th><th>Unknown</th></tr></thead><tbody>{Object.entries(data.keywords).map(([word, row]) => <tr key={word}><th scope="row">{word}</th><td>{row.total}</td><td>{row.positive}</td><td>{row.negative}</td><td>{row.neutral}</td><td>{row.unknown}</td></tr>)}</tbody></table></div></section>}
      <div className="v2-grid">{[["Hashtag teratas", data.hashtags], ["Kata teratas", data.words]].map(([title, items]) => <section className="v2-card" key={String(title)}><h3>{title as string}</h3><p>Frekuensi record, bukan frekuensi pengulangan dalam satu record.</p><div className="v2-table"><table><thead><tr><th>Kata</th><th>Record</th></tr></thead><tbody>{(items as Result["words"]).map(item => <tr key={item.name}><td>{item.name}</td><td>{item.records}</td></tr>)}</tbody></table></div></section>)}</div>
      <ContentTable title="Konten positif teratas" items={data.top_positive} /><ContentTable title="Konten negatif teratas" items={data.top_negative} />
      {data.authors && <section className="v2-card"><h3>Ranking akun sumber berlabel</h3><p>Urutan jumlah record, maksimal 100 label. Identitas dipisahkan menurut platform dan kolom author/author_id; bukan jumlah orang unik atau verifikasi akun publik. {data.authors.labelled_records} record berlabel; {data.authors.missing_or_unsupported_label_records} tanpa label yang didukung.{data.authors.truncated ? " Daftar dibatasi." : ""}</p><div className="v2-table"><table><thead><tr><th>Akun sumber</th><th>Kolom sumber</th><th>Platform</th><th>Record</th><th>Engagement</th><th>Positif</th><th>Negatif</th><th>Netral</th><th>Unknown</th></tr></thead><tbody>{data.authors.items.map(row => <tr key={JSON.stringify([row.platform, row.identity_field, row.author])}><th scope="row">{row.author}</th><td>{row.identity_field}</td><td>{row.platform ?? "Tidak tersedia"}</td><td>{row.total}</td><td>{number(row.engagement)}</td><td>{row.positive}</td><td>{row.negative}</td><td>{row.neutral}</td><td>{row.unknown}</td></tr>)}</tbody></table></div></section>}
      <ul>{data.limitations.map(text => <li key={text}>{text}</li>)}</ul><button className="secondary-button" onClick={download}>Ekspor analisis percakapan JSON</button>
    </>}
  </section>;
}
