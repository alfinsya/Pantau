import { useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { Check, FileUp, Plus, RefreshCw, UploadCloud } from 'lucide-react'
import { api, ApiError } from './api'
import type { Role } from './api'
import type { Project } from './projects'
import { Dialog, ErrorNotice } from './ui'

type Source = { id: string; name: string; provider: string; status: string; permission_note: string; retention_note: string }
type Issue = { row_number: number; code: string; field: string; message: string }
type Batch = { id: string; job_id: string; status: string; created_at: string; accepted_count: number; duplicate_count: number; rejected_count: number; total_rows: number; file_hash: string }
type Job = { id: string; batch_id: string; status: string; progress: number; attempts: number; message: string; error_code: string | null; waiting_for_worker: boolean; accepted_count: number; duplicate_count: number; rejected_count: number }
type Preview = { file_hash: string; bytes: number; columns: string[]; column_mapping: Record<string,string>; total_rows: number; valid_count: number; duplicate_count: number; rejected_count: number; requires_timezone: boolean; preview: { row_number: number; text: string; published_at: string | null; status: string }[]; issues: Issue[]; issues_total: number }
type DataStatus = { has_imported_data: boolean; last_import_at: string | null; dataset_revision: number | null }
const labels: Record<string,string> = { queued: 'Dalam antrean', running: 'Sedang diproses', retrying: 'Retry terjadwal', succeeded: 'Selesai', failed: 'Gagal' }
const terminal = (status: string) => status === 'succeeded' || status === 'failed'

export function useImportDataStatus(projectId: string, refreshKey: string): {key: string; data?: DataStatus; error?: ApiError} {
  const key = projectId+':'+refreshKey
  const [state, setState] = useState<{ key: string; data?: DataStatus; error?: ApiError }>({ key: '' })
  useEffect(() => {
    if (!projectId) return
    const abort = new AbortController()
    void api<DataStatus>(`/v1/projects/${projectId}/data-status`, { signal: abort.signal }).then(data => {
      if (!abort.signal.aborted) setState({ key, data })
    }).catch((error: ApiError) => { if (!abort.signal.aborted) setState({ key, error }) })
    return () => abort.abort()
  }, [projectId,key])
  return state.key === key ? state : { key }
}

function Counts({ accepted_count, duplicate_count, rejected_count, previewMode=false }: { accepted_count: number; duplicate_count: number; rejected_count: number; previewMode?: boolean }) {
  return <dl className="import-counts"><div><dt>{previewMode?'Baris valid':'Baris diterima'}</dt><dd>{accepted_count}</dd></div><div><dt>Duplikat</dt><dd>{duplicate_count}</dd></div><div><dt>Ditolak</dt><dd>{rejected_count}</dd></div></dl>
}
function Issues({ items }: { items: Issue[] }) {
  return <div className="import-table-scroll" tabIndex={0} aria-label="Tabel masalah baris"><table className="import-table"><thead><tr><th>Baris</th><th>Kolom</th><th>Masalah</th></tr></thead><tbody>{items.map(i => <tr key={i.row_number}><td>{i.row_number}</td><td>{i.field}<small>{i.code}</small></td><td>{i.message}</td></tr>)}</tbody></table></div>
}

export function ImportPage({ project, role }: { project: Project; role: Role }) {
  const base = `/v1/projects/${project.id}`
  const writer = role !== 'viewer'
  const [sources, setSources] = useState<Source[]>([])
  const [history, setHistory] = useState<Batch[]>([])
  const [sourceId, setSourceId] = useState('')
  const [sourceOpen, setSourceOpen] = useState(false)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<ApiError | null>(null)
  const [file, setFile] = useState<File | null>(null)
  const [zone, setZone] = useState('')
  const [zones, setZones] = useState<string[]>([])
  const [preview, setPreview] = useState<Preview | null>(null)
  const [pending, setPending] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [jobId, setJobId] = useState('')
  const [job, setJob] = useState<Job | null>(null)
  const [issues, setIssues] = useState<Issue[]>([])
  const [moreIssues, setMoreIssues] = useState(false)
  const [paused, setPaused] = useState(false)
  const [pollRevision, setPollRevision] = useState(0)
  const fileRef = useRef<HTMLInputElement>(null)
  const draft = useRef(0)
  const idem = useRef(crypto.randomUUID())
  const mounted = useRef(true)
  useEffect(() => { mounted.current = true; return () => { mounted.current = false } }, [])
  const load = useCallback(async (signal?: AbortSignal) => {
    const [s,h] = await Promise.all([api<Source[]>(base+'/sources',{ signal }),api<Batch[]>(base+'/imports',{ signal })])
    if (!signal?.aborted && mounted.current) { setSources(s); setHistory(h); setSourceId(old => old || s[0]?.id || '') }
  }, [base])
  useEffect(() => {
    const abort = new AbortController()
    void load(abort.signal).catch((e: ApiError) => { if (!abort.signal.aborted) setError(e) }).finally(() => { if (!abort.signal.aborted) setLoading(false) })
    void api<string[]>('/v1/timezones', { signal: abort.signal }).then(setZones).catch(() => {})
    return () => abort.abort()
  }, [load])
  function invalidate() { ++draft.current; setPreview(null); setConfirm(false); setError(null); idem.current = crypto.randomUUID() }
  function chooseFile(next: File | null) {
    invalidate(); setFile(next)
    if (next && next.size > 10*1024*1024) setError(new ApiError(413, 'Batas file pilot adalah 10 MB.'))
  }
  function form() {
    const data = new FormData()
    if (file) data.append('file', file)
    data.append('source_id',sourceId); data.append('schema_version','1')
    if (zone) data.append('import_timezone',zone)
    return data
  }
  async function validate() {
    if (!file || !sourceId) return
    const version = draft.current
    setPending(true); setError(null); setPreview(null)
    try {
      const result = await api<Preview>(base+'/imports/preview', { method: 'POST', body: form() })
      if (version === draft.current && mounted.current) setPreview(result)
    } catch (e) { if (version === draft.current && mounted.current) setError(e as ApiError) }
    finally { if (mounted.current) setPending(false) }
  }
  async function execute() {
    setPending(true); setError(null)
    try {
      const result = await api<{ batch_id: string; job_id: string; status: string }>(base+'/imports', { method: 'POST', body: form(), headers: { 'Idempotency-Key': idem.current } })
      if (!mounted.current) return
      setConfirm(false); setJob(null); setIssues([]); setPaused(false); setJobId(result.job_id); setPollRevision(n=>n+1)
      await load()
    } catch (e) { if (mounted.current) setError(e as ApiError) }
    finally { if (mounted.current) setPending(false) }
  }
  useEffect(() => {
    if (!jobId) return
    let timer: ReturnType<typeof setTimeout> | undefined
    const abort = new AbortController(), started = Date.now()
    async function poll() {
      try {
        const value = await api<Job>('/v1/jobs/'+jobId,{ signal: abort.signal })
        if (abort.signal.aborted) return
        setJob(value); setPaused(false)
        if (terminal(value.status)) {
          await load(abort.signal)
          const rows = await api<Issue[]>(`${base}/imports/${value.batch_id}/issues`,{ signal: abort.signal })
          if (!abort.signal.aborted) { setIssues(rows); setMoreIssues(rows.length === 100) }
        } else if (Date.now()-started > 120000) setPaused(true)
        else timer = setTimeout(() => void poll(),1500)
      } catch (e) { if (!abort.signal.aborted) { setError(e as ApiError); setPaused(true) } }
    }
    void poll()
    return () => { abort.abort(); if (timer) clearTimeout(timer) }
  }, [jobId, pollRevision, base, load])
  async function nextIssues() {
    if (!job || !issues.length) return
    try { const rows = await api<Issue[]>(`${base}/imports/${job.batch_id}/issues?after_row=${issues[issues.length-1].row_number}`); if (mounted.current) { setIssues(old=>[...old,...rows]); setMoreIssues(rows.length===100) } }
    catch (e) { if (mounted.current) setError(e as ApiError) }
  }
  async function older() {
    if (!history.length) return
    try { const rows = await api<Batch[]>(base+'/imports?before='+encodeURIComponent(history[history.length-1].created_at)); if (mounted.current) setHistory(old=>[...old,...rows]) }
    catch (e) { if (mounted.current) setError(e as ApiError) }
  }
  if (loading) return <div className="loading-panel" role="status">Memuat sumber dan histori impor…</div>
  return <section className="import-page">
    <div className="section-title"><div><h2>Impor CSV</h2><p>Sumber yang jelas. Validasi lebih dahulu. Publikasi setelah selesai.</p></div><a className="secondary-button" href="/mentions_template.csv" download>Unduh template kosong</a></div>
    {error && <ErrorNotice error={error} onRetry={() => { setError(null); void load().catch(setError) }} />}
    <div className="import-sources panel"><div className="panel-title"><h3>Sumber CSV</h3>{role==='owner' && <button className="secondary-button" onClick={()=>setSourceOpen(true)}><Plus size={16}/>Tambah sumber</button>}</div>
      {!sources.length ? <p>Belum ada sumber CSV. Pemilik dapat menambahkan sumber dengan catatan izin dan retensi.</p> : <ul>{sources.map(s=><li key={s.id}><strong>{s.name}</strong><span>{s.provider} · Impor CSV</span><small>{s.permission_note || 'Hak penggunaan belum dicatat.'} {s.retention_note || 'Retensi sumber belum dicatat.'}</small></li>)}</ul>}
    </div>
    {!writer ? <div className="role-notice">Anda memiliki akses Pembaca. Anda dapat melihat histori dan masalah baris; impor memerlukan Pemilik atau Analis.</div> : <div className="panel import-upload">
      <div className="import-step"><span>01</span><div><h3>Siapkan file dan sumber</h3><p>UTF-8, pemisah koma · maksimal 10 MB dan 50.000 baris.</p></div></div>
      <label className="drop-zone" onDragOver={e=>e.preventDefault()} onDrop={e=>{e.preventDefault(); if (!pending) chooseFile(e.dataTransfer.files[0]??null)}}><UploadCloud size={32}/><strong>Letakkan CSV di sini atau pilih file</strong><span>File diperiksa sebagai teks; formula dan URL tidak dijalankan.</span><span className="secondary-button">Pilih file CSV</span><input ref={fileRef} aria-label="File CSV" type="file" accept=".csv,text/csv" disabled={pending} onChange={e=>chooseFile(e.target.files?.[0]??null)}/></label>
      {file && <div className="file-metadata"><FileUp size={20}/><span><strong>{file.name}</strong><small>{(file.size/1024).toLocaleString('id-ID',{maximumFractionDigits:1})} KB · Schema 1</small></span></div>}
      <div className="import-fields"><label>Sumber impor<select aria-label="Sumber impor" value={sourceId} disabled={pending} onChange={e=>{invalidate();setSourceId(e.target.value)}}><option value="">Pilih sumber CSV</option>{sources.map(s=><option value={s.id} key={s.id}>{s.name}</option>)}</select></label>
      <label>Timezone impor (untuk timestamp tanpa offset)<input aria-label="Timezone impor" list="import-zones" value={zone} disabled={pending} placeholder="Pilih secara eksplisit bila diperlukan" onChange={e=>{invalidate();setZone(e.target.value)}}/><datalist id="import-zones">{zones.map(z=><option value={z} key={z}/>)}</datalist></label></div>
      <p className="field-help">Timezone proyek {project.timezone} tidak diterapkan diam-diam. Waktu DST ambigu wajib memakai offset ISO 8601.</p>
      <button className="primary-button" disabled={pending || !file || !sourceId || (file?.size??0)>10*1024*1024} onClick={()=>void validate()}><Check size={16}/>{pending ? 'Memproses permintaan…' : 'Validasi & preview'}</button>
    </div>}
    {preview && <section className="panel import-preview"><div className="import-step"><span>02</span><div><h3>Preview validasi</h3><p>{preview.total_rows} baris diperiksa. Dataset belum berubah.</p></div></div>
      <Counts previewMode accepted_count={preview.valid_count} duplicate_count={preview.duplicate_count} rejected_count={preview.rejected_count}/><p>Baris valid pada preview masih dapat menjadi duplikat terhadap data yang sudah diimpor.</p>
      <details><summary>Pemetaan kolom otomatis dan hash file</summary><p>Nama kolom mengikuti template; pemetaan tidak menebak nilai.</p><code className="file-hash">{preview.file_hash}</code><ul>{Object.entries(preview.column_mapping).map(([a,b])=><li key={a}><code>{a}</code> → <code>{b}</code></li>)}</ul></details>
      {preview.requires_timezone && <div className="role-notice" role="alert">Ada timestamp tanpa offset. Pilih timezone impor lalu jalankan preview kembali.</div>}
      <div className="import-table-scroll" tabIndex={0} role="region" aria-label="Preview CSV"><table className="import-table"><thead><tr><th>Baris</th><th>Teks (maks. 240 karakter)</th><th>Waktu UTC</th><th>Validasi</th></tr></thead><tbody>{preview.preview.map(r=><tr key={r.row_number}><td>{r.row_number}</td><td>{r.text}</td><td>{r.published_at??'—'}</td><td>{r.status==='valid'?'Valid':r.status}</td></tr>)}</tbody></table></div><small>Menampilkan paling banyak 20 baris preview.</small>
      {!!preview.issues.length && <><h4>Masalah validasi ({preview.issues_total})</h4><Issues items={preview.issues}/><small>Preview menampilkan paling banyak 100 masalah. Hasil batch menyediakan seluruh masalah melalui pagination.</small></>}
      {!preview.total_rows && <p role="alert">File hanya berisi header. Tidak ada baris untuk diimpor.</p>}
      <button className="primary-button" disabled={!preview.total_rows || preview.requires_timezone || !preview.valid_count || pending} onClick={()=>setConfirm(true)}>Lanjut ke konfirmasi</button>
    </section>}
    {jobId && <section className="panel import-job" aria-label="Status impor"><h3>Status impor</h3>{job ? <><span className={`import-status status-${job.status}`}>{labels[job.status]}</span><p role="status">{job.message}</p><progress max={100} value={job.progress} aria-label="Kemajuan impor"/><p>Percobaan {job.attempts} dari maksimal 4.</p>{job.waiting_for_worker && !terminal(job.status) && <p className="role-notice">Job belum selesai. Pastikan proses worker lokal berjalan; job tetap tersimpan di PostgreSQL.</p>}{terminal(job.status) && <Counts {...job}/ >}{job.error_code && <p role="alert">Kode: {job.error_code}. Tinjau file/izin dan buat impor baru setelah penyebab diselesaikan.</p>}{job.status==='succeeded' && <p>Data tersimpan. Grafik menunggu snapshot M05/M06; impor CSV bukan monitoring langsung.</p>}</> : <p role="status">Mengambil status job tersimpan…</p>}
      {paused && <div className="role-notice">Pemantauan dijeda. Ini tidak membatalkan job. Periksa worker lalu segarkan status.</div>}
      <button className="secondary-button" onClick={()=>{setPaused(false);setError(null);setPollRevision(n=>n+1)}}><RefreshCw size={15}/>Segarkan status</button>
      {!!issues.length && <><h4>Masalah baris impor</h4><Issues items={issues}/>{moreIssues && <button className="secondary-button" onClick={()=>void nextIssues()}>Muat masalah berikutnya</button>}</>}
    </section>}
    <section className="panel import-history"><div className="panel-title"><h3>Histori impor</h3><button className="secondary-button" onClick={()=>void load().catch(setError)}><RefreshCw size={15}/>Muat ulang histori</button></div>
      {!history.length ? <p>Belum ada impor pada proyek ini. Preview tidak menambah histori atau dataset.</p> : <div className="import-table-scroll" tabIndex={0} role="region" aria-label="Histori impor"><table className="import-table"><thead><tr><th>Dibuat (UTC)</th><th>Status</th><th>Diterima / duplikat / ditolak</th><th>Detail</th></tr></thead><tbody>{history.map(b=><tr key={b.id}><td>{new Date(b.created_at).toISOString().replace('T',' ').slice(0,19)}</td><td>{labels[b.status]}</td><td>{b.accepted_count} / {b.duplicate_count} / {b.rejected_count}</td><td><button className="text-button" onClick={()=>{setIssues([]);setMoreIssues(false);setJob(null);setJobId(b.job_id);setPollRevision(n=>n+1)}}>Lihat hasil impor</button></td></tr>)}</tbody></table></div>}
      {history.length>=50 && <button className="secondary-button" onClick={()=>void older()}>Muat histori lebih lama</button>}
    </section>
    {confirm && <Dialog title="Konfirmasi impor CSV" onClose={()=>{if(!pending)setConfirm(false)}}><p>Jalankan job untuk file {file?.name} pada sumber yang dipilih? Baris valid akan diproses; baris ditolak tetap dicatat.</p><p>Pastikan Anda mempunyai hak memproses data ini. Preview tidak membuktikan hak penggunaan.</p>{preview && <Counts accepted_count={preview.valid_count} duplicate_count={preview.duplicate_count} rejected_count={preview.rejected_count}/ >}{error && <ErrorNotice error={error}/>}<div className="dialog-actions"><button className="secondary-button" disabled={pending} onClick={()=>setConfirm(false)}>Batal</button><button className="primary-button" disabled={pending} onClick={()=>void execute()}>{pending?'Mengirim…':'Jalankan impor'}</button></div></Dialog>}
    {sourceOpen && <SourceForm base={base} onClose={()=>setSourceOpen(false)} onSaved={async s=>{setSourceId(s.id);invalidate();setSourceOpen(false);await load()}}/>}
  </section>
}

function SourceForm({ base, onClose, onSaved }: { base: string; onClose: ()=>void; onSaved: (source: Source)=>Promise<void> }) {
  const [name,setName]=useState(''), [provider,setProvider]=useState(''), [permission,setPermission]=useState(''), [retention,setRetention]=useState('')
  const [error,setError]=useState<ApiError|null>(null), [pending,setPending]=useState(false)
  async function submit(e: FormEvent) {
    e.preventDefault();setPending(true);setError(null)
    try {const s=await api<Source>(base+'/sources',{method:'POST',body:JSON.stringify({name,provider,permission_note:permission,retention_note:retention})});await onSaved(s)}
    catch(e){setError(e as ApiError)} finally{setPending(false)}
  }
  return <Dialog title="Tambah sumber CSV" onClose={onClose}><form onSubmit={e=>void submit(e)}><p>Identitas sumber dipilih dari aplikasi, bukan dipercaya dari kolom CSV. Catatan izin/retensi tidak menggantikan verifikasi M00.</p><label>Nama sumber<input required maxLength={100} value={name} onChange={e=>setName(e.target.value)}/></label><label>Provider / pemilik data<input required maxLength={100} value={provider} onChange={e=>setProvider(e.target.value)}/></label><label>Catatan hak penggunaan<textarea maxLength={1000} value={permission} onChange={e=>setPermission(e.target.value)}/></label><label>Catatan retensi sumber<textarea maxLength={1000} value={retention} onChange={e=>setRetention(e.target.value)}/></label>{error&&<ErrorNotice error={error}/>}<div className="dialog-actions"><button type="button" className="secondary-button" onClick={onClose}>Batal</button><button className="primary-button" disabled={pending}>Simpan sumber</button></div></form></Dialog>
}
