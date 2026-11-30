import { useCallback, useEffect, useState } from 'react'
import type { FormEvent } from 'react'
import { ArrowRight, Check, Clock3, FolderOpen, Globe2, History, LoaderCircle, Pencil, Plus, Settings2, Tags, X } from 'lucide-react'
import { api, ApiError } from './api'
import type { Workspace } from './api'
import { Dialog, ErrorNotice } from './ui'

export type Project = { id: string; workspace_id: string; name: string; timezone: string; version: number; created_at: string; updated_at: string }
type MatchMode = 'literal_tokens' | 'confirmed_assignment'
export type Rule = { workspace_id: string; project_id: string; brand_id: string; version: number; brand_name: string; aliases: string[]; match_mode: MatchMode; normalizer_version: string; tokenizer_version: string; unicode_version: string; normalized_terms: string[]; tokenized_terms: string[][]; created_by: string; created_at: string }
export type Brand = { id: string; workspace_id: string; project_id: string; name: string; current_rule_version: number; current_rule: Rule; created_at: string; updated_at: string }
type Resource<T> = { key: string; data: T[]; loading: boolean; error: ApiError | null }

// Results are gated by resource key during render, before effects run. A late response never
// exposes projects/brands from the previous workspace/project while the next request is pending.
function useList<T>(key: string, path: string) {
  const [state, setState] = useState<Resource<T>>({ key: '', data: [], loading: false, error: null })
  const [revision, setRevision] = useState(0)
  useEffect(() => {
    if (!key) return
    const controller = new AbortController()
    setState({ key, data: [], loading: true, error: null })
    void api<T[]>(path, { signal: controller.signal }).then((data) => {
      if (!controller.signal.aborted) setState({ key, data, loading: false, error: null })
    }).catch((cause: unknown) => {
      if (!controller.signal.aborted) setState({ key, data: [], loading: false, error: cause as ApiError })
    })
    return () => controller.abort()
  }, [key, path, revision])
  const reload = useCallback(() => setRevision((previous) => previous + 1), [])
  const current = state.key === key ? state : { key, data: [], loading: !!key, error: null }
  return { ...current, reload }
}

export function useProjects(workspaceId: string, routeProjectId: string) {
  const catalog = useList<Project>(workspaceId, `/v1/projects?workspace_id=${workspaceId}`)
  const project = routeProjectId ? catalog.data.find((item) => item.id === routeProjectId) : catalog.data[0]
  const brands = useList<Brand>(project?.id ?? '', `/v1/projects/${project?.id ?? ''}/brands`)
  const [selection, setSelection] = useState({ projectId: '', brandId: '' })
  const brand = (selection.projectId === project?.id ? brands.data.find((item) => item.id === selection.brandId) : undefined) ?? brands.data[0]
  return { catalog, project, brands, brand, selectBrand: (id: string) => setSelection({ projectId: project?.id ?? '', brandId: id }) }
}
export type ProjectState = ReturnType<typeof useProjects>

const modeLabel: Record<MatchMode, string> = { literal_tokens: 'Token literal', confirmed_assignment: 'Penetapan dengan konfirmasi' }
const when = (value: string, timezone: string) => {
  try { return new Intl.DateTimeFormat('id-ID', { dateStyle: 'medium', timeStyle: 'short', timeZone: timezone }).format(new Date(value)) }
  catch { return new Intl.DateTimeFormat('id-ID', { dateStyle: 'medium', timeStyle: 'short', timeZone: 'UTC' }).format(new Date(value)) + ' (UTC; timezone proyek belum didukung browser)' }
}

function ProjectForm({ workspace, project, onClose, onSaved }: { workspace: Workspace; project?: Project; onClose: () => void; onSaved: (project: Project) => void }) {
  const [name, setName] = useState(project?.name ?? '')
  const [timezone, setTimezone] = useState(project?.timezone ?? 'Asia/Jakarta')
  const [zones, setZones] = useState<string[]>([])
  const [error, setError] = useState<ApiError | null>(null)
  const [localIssue, setLocalIssue] = useState('')
  const [pending, setPending] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    void api<string[]>('/v1/timezones', { signal: controller.signal }).then(setZones).catch(() => {})
    return () => controller.abort()
  }, [])
  async function submit(event: FormEvent) {
    event.preventDefault(); setError(null); setLocalIssue('')
    if (!name.trim() || name.trim().length > 100) { setLocalIssue('Nama proyek wajib berisi 1–100 karakter.'); return }
    if (!timezone.trim() || (zones.length > 0 && !zones.includes(timezone.trim()))) { setLocalIssue('Pilih timezone IANA yang valid, seperti Asia/Jakarta.'); return }
    setPending(true)
    try {
      const result = await api<Project>(project ? `/v1/projects/${project.id}` : '/v1/projects', {
        method: project ? 'PUT' : 'POST', body: JSON.stringify({ name: name.trim(), timezone: timezone.trim(),
          ...(project ? { expected_version: project.version } : { workspace_id: workspace.id }) }),
      })
      onSaved(result); onClose()
    } catch (cause) { setError(cause as ApiError) } finally { setPending(false) }
  }
  return <Dialog title={project ? 'Pengaturan proyek' : 'Buat proyek'} onClose={onClose}>
    <p className="dialog-intro">Pisahkan brand dan konteks analisis dalam ruang kerja {workspace.name}. Membuat proyek tidak memulai monitoring.</p>
    <form noValidate onSubmit={submit}><label htmlFor="project-name">Nama proyek</label>
      <input id="project-name" value={name} maxLength={100} onChange={(e) => setName(e.target.value)} required autoFocus placeholder="Nama proyek Anda" />
      <label className="form-label-spaced" htmlFor="project-timezone">Timezone proyek</label>
      <input id="project-timezone" value={timezone} onChange={(e) => setTimezone(e.target.value)} list="project-timezones" required aria-describedby="timezone-help" />
      <datalist id="project-timezones">{zones.map((zone) => <option key={zone} value={zone} />)}</datalist>
      <p id="timezone-help" className="field-help">Default Asia/Jakarta. Timezone ini menjadi konteks proyek; timestamp impor tanpa offset tetap memerlukan konfirmasi tersendiri.</p>
      {localIssue && <p className="field-error" role="alert">{localIssue}</p>}{error && <ErrorNotice error={error} />}
      {error?.status === 409 && <p className="field-help">Tutup form dan muat ulang proyek untuk meninjau perubahan sebelum mengedit lagi.</p>}
      <div className="dialog-actions"><button type="button" className="secondary-button" onClick={onClose}>Batal</button>
        <button className="primary-button" disabled={pending}>{pending && <LoaderCircle size={16} className="spin" />}{project ? 'Simpan pengaturan' : 'Buat proyek'}</button></div>
    </form></Dialog>
}

function BrandForm({ project, brand, onClose, onSaved }: { project: Project; brand?: Brand; onClose: () => void; onSaved: () => void }) {
  const [name, setName] = useState(brand?.name ?? '')
  const [aliases, setAliases] = useState<string[]>(brand?.current_rule.aliases ?? [])
  const [draftAlias, setDraftAlias] = useState('')
  const [mode, setMode] = useState<MatchMode>(brand?.current_rule.match_mode ?? 'literal_tokens')
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)
  const [localIssue, setLocalIssue] = useState('')
  function addAlias() {
    if (!draftAlias.trim()) { setLocalIssue('Isi alias sebelum menambahkannya.'); return }
    if (draftAlias.trim().length > 100 || aliases.length >= 50) { setLocalIssue('Maksimal 50 alias, masing-masing 1–100 karakter.'); return }
    setAliases((previous) => [...previous, draftAlias.trim()]); setDraftAlias(''); setLocalIssue('')
  }
  async function submit(event: FormEvent) {
    event.preventDefault(); setLocalIssue(''); setError(null)
    if (!name.trim()) { setLocalIssue('Nama brand wajib diisi.'); return }
    const candidateAliases = draftAlias.trim() ? [...aliases, draftAlias.trim()] : aliases
    if (candidateAliases.length > 50) { setLocalIssue('Maksimal 50 alias per brand.'); return }
    setPending(true)
    try {
      await api<Brand>(`/v1/projects/${project.id}/brands${brand ? `/${brand.id}` : ''}`, {
        method: brand ? 'PUT' : 'POST', body: JSON.stringify({ name: name.trim(), aliases: candidateAliases,
          match_mode: mode, ...(brand ? { expected_version: brand.current_rule_version } : {}) }),
      })
      onSaved(); onClose()
    } catch (cause) { setError(cause as ApiError) } finally { setPending(false) }
  }
  return <Dialog title={brand ? 'Edit brand dan aturan' : 'Tambah brand'} onClose={onClose}>
    <form noValidate onSubmit={submit}><p className="dialog-intro">{brand ? `Versi aktif v${brand.current_rule_version}. Perubahan membuat versi baru; histori lama dipertahankan.` : 'Nama brand menjadi istilah utama. Tambahkan alias yang benar-benar ingin Anda cocokkan.'}</p>
      <label htmlFor="brand-name">Nama brand</label><input id="brand-name" value={name} maxLength={100} required onChange={(e) => setName(e.target.value)} autoFocus placeholder="Nama brand Anda" />
      <label className="form-label-spaced" htmlFor="brand-alias">Alias brand</label><div className="alias-input"><input id="brand-alias" value={draftAlias} maxLength={100} onChange={(e) => setDraftAlias(e.target.value)} placeholder="Masukkan alias" onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); addAlias() } }} />
        <button type="button" className="secondary-button" onClick={addAlias}>Tambah alias</button></div>
      <div className="alias-chips">{aliases.map((alias, i) => <span className="alias-chip" key={i}>{alias}<button type="button" aria-label={`Hapus alias ${alias}`} onClick={() => setAliases((previous) => previous.filter((_, index) => index !== i))}><X size={13} /></button></span>)}</div>
      <p className="field-help">Opsional, maksimal 50 alias. Server menolak duplikasi setelah Unicode NFKC + casefold, termasuk alias yang sama dengan nama brand.</p>
      <label className="form-label-spaced" htmlFor="match-mode">Mode pencocokan</label><select id="match-mode" className="form-select" value={mode} onChange={(e) => setMode(e.target.value as MatchMode)}>
        <option value="literal_tokens">Token literal</option><option value="confirmed_assignment">Penetapan dengan konfirmasi</option></select>
      <p className="rule-explanation">{mode === 'literal_tokens' ? 'Mencocokkan urutan token utuh setelah normalisasi. Bukan pencarian semantik atau monitoring langsung. Tanda baca menjadi pemisah token.' : 'Tidak mencocokkan teks secara otomatis. Penetapan mention nantinya memerlukan konfirmasi pengguna; memilih mode ini belum menetapkan mention apa pun.'}</p>
      {localIssue && <p className="field-error" role="alert">{localIssue}</p>}{error && <ErrorNotice error={error} />}
      {error?.status === 409 && <p className="field-help">Nama mungkin sudah dipakai, atau versi berubah. Tutup form dan muat ulang sebelum mencoba kembali.</p>}
      <div className="dialog-actions"><button type="button" className="secondary-button" onClick={onClose}>Batal</button><button className="primary-button" disabled={pending}>{pending && <LoaderCircle size={16} className="spin" />}{brand ? 'Simpan aturan' : 'Tambah brand'}</button></div>
    </form></Dialog>
}

function RuleHistory({ project, brand, onClose }: { project: Project; brand: Brand; onClose: () => void }) {
  const versions = useList<Rule>(brand.id, `/v1/projects/${project.id}/brands/${brand.id}/rule-versions`)
  return <Dialog title="Histori aturan brand" onClose={onClose}><p className="dialog-intro">{brand.name} · Definisi tersimpan bersifat immutable. Waktu ditampilkan dalam {project.timezone}.</p>
    {versions.loading ? <p role="status">Memuat histori aturan…</p> : versions.error ? <ErrorNotice error={versions.error} onRetry={versions.reload} /> : <ol className="rule-history">{versions.data.map((rule) => <li key={rule.version}>
      <div className="history-heading"><strong>Versi {rule.version}</strong>{rule.version === brand.current_rule_version && <span className="badge">AKTIF</span>}</div>
      <h3>{rule.brand_name}</h3><p>{modeLabel[rule.match_mode]}</p><div className="alias-chips">{rule.aliases.length ? rule.aliases.map((alias) => <span key={alias} className="alias-chip">{alias}</span>) : <span className="field-help">Tanpa alias tambahan</span>}</div>
      <small><Clock3 size={12} /> {when(rule.created_at, project.timezone)}</small>
      <details><summary>Detail normalisasi dan provenance</summary><dl><dt>Normalisasi</dt><dd>{rule.normalizer_version}</dd><dt>Tokenizer</dt><dd>{rule.tokenizer_version}</dd><dt>Unicode</dt><dd>{rule.unicode_version}</dd><dt>Pembuat versi</dt><dd>{rule.created_by}</dd></dl></details>
    </li>)}</ol>}</Dialog>
}

export function ProjectManager({ workspace, state, routeProjectId, onChoose, onOverview, onNotice }: { workspace?: Workspace; state: ProjectState; routeProjectId: string; onChoose: (id: string) => void; onOverview: () => void; onNotice: (message: string) => void }) {
  const [form, setForm] = useState<'create' | 'settings' | null>(null)
  const [brandForm, setBrandForm] = useState<Brand | 'create' | null>(null)
  const [history, setHistory] = useState<Brand | null>(null)
  const { catalog, project, brands } = state
  const canWrite = !!workspace && workspace.role !== 'viewer'
  if (!workspace) return <div className="panel manager-empty"><FolderOpen size={30} /><h2>Pilih ruang kerja terlebih dahulu</h2><p>Proyek dan brand tersimpan dalam ruang kerja yang Anda miliki aksesnya.</p></div>
  if (catalog.loading) return <div className="loading-panel" role="status"><LoaderCircle className="spin" /> Memuat proyek…</div>
  if (catalog.error) return <ErrorNotice error={catalog.error} onRetry={catalog.reload} />
  if (routeProjectId && !project) return <div className="error-notice" role="alert">Proyek tidak ditemukan pada ruang kerja aktif. Pilih ruang kerja yang benar atau buka daftar proyek.</div>
  return <section className="project-manager">
    <div className="manager-toolbar"><div><h2>{routeProjectId && project ? project.name : 'Proyek & brand'}</h2><p>{routeProjectId ? 'Pengaturan dan definisi brand yang tersimpan.' : `Kelola konteks analisis dalam ${workspace.name}.`}</p></div>
      <div className="manager-actions">{routeProjectId && <button className="secondary-button" onClick={onOverview}>Buka ringkasan <ArrowRight size={15} /></button>}
        {canWrite && <button className="primary-button" onClick={() => { onNotice(''); setForm(routeProjectId ? 'settings' : 'create') }}>{routeProjectId ? <Settings2 size={16} /> : <Plus size={16} />}{routeProjectId ? 'Pengaturan proyek' : 'Buat proyek'}</button>}</div></div>
    {!canWrite && <p className="permission-notice">Anda memiliki akses Pembaca. Pengaturan dapat diubah oleh Pemilik atau Analis.</p>}
    {!routeProjectId ? !catalog.data.length ? <div className="panel manager-empty"><FolderOpen size={34} /><h3>Belum ada proyek</h3><p>Mulai dengan membuat proyek dan menentukan timezone. Tidak ada dataset atau brand contoh yang ditambahkan otomatis.</p>{canWrite && <button className="text-button" onClick={() => setForm('create')}>Buat proyek pertama <Plus size={15} /></button>}</div> :
      <div className="project-grid">{catalog.data.map((item) => <article className="panel project-card" key={item.id}><span className="project-icon"><FolderOpen size={22} /></span><h3>{item.name}</h3><p><Globe2 size={14} />{item.timezone}</p><span className="muted-tag">Belum ada dataset</span><button className="text-button" onClick={() => { onNotice(''); onChoose(item.id) }} aria-label={`Kelola proyek ${item.name}`}>Kelola proyek <ArrowRight size={15} /></button></article>)}</div> : project && <>
      <div className="project-detail-meta"><span><Globe2 size={15} />{project.timezone}</span><span>Pengaturan v{project.version}</span><span>Diperbarui {when(project.updated_at, project.timezone)}</span></div>
      <div className="section-title"><div><h2>Brand dalam proyek</h2><p>Aturan jelas, histori versi tetap terjaga.</p></div>{canWrite && <button className="primary-button" onClick={() => { onNotice(''); setBrandForm('create') }}><Plus size={15} />Tambah brand</button>}</div>
      {brands.loading ? <p role="status">Memuat brand…</p> : brands.error ? <ErrorNotice error={brands.error} onRetry={brands.reload} /> : !brands.data.length ? <div className="panel manager-empty"><Tags size={30} /><h3>Belum ada brand</h3><p>Tambahkan nama brand dan alias untuk menyiapkan aturan pencocokan.</p></div> : <div className="brand-list">{brands.data.map((item) => <article key={item.id} className="panel brand-card"><div className="brand-card-main"><span className="project-icon"><Tags size={20} /></span><div><h3>{item.name}</h3><p>{modeLabel[item.current_rule.match_mode]} · Aturan v{item.current_rule_version}</p></div></div><div className="alias-chips">{item.current_rule.aliases.map((alias) => <span className="alias-chip" key={alias}>{alias}</span>)}{!item.current_rule.aliases.length && <span className="field-help">Tanpa alias tambahan</span>}</div><div className="brand-actions"><button className="secondary-button" onClick={() => setHistory(item)} aria-label={`Histori aturan ${item.name}`}><History size={15} />Histori aturan</button>{canWrite && <button className="secondary-button" onClick={() => { onNotice(''); setBrandForm(item) }} aria-label={`Edit brand ${item.name}`}><Pencil size={15} />Edit brand</button>}</div></article>)}</div>}
      <div className="project-scope-note"><Check size={17} /><p>Konfigurasi tersimpan di PostgreSQL. Belum ada ingestion, analitik, pencarian semantik, atau monitoring langsung.</p></div>
    </>}
    {form && <ProjectForm project={form === 'settings' ? project : undefined} workspace={workspace} onClose={() => setForm(null)} onSaved={(saved) => { catalog.reload(); onChoose(saved.id); onNotice('Proyek berhasil disimpan.') }} />}
    {brandForm && project && <BrandForm brand={brandForm === 'create' ? undefined : brandForm} project={project} onClose={() => setBrandForm(null)} onSaved={() => { brands.reload(); onNotice('Brand dan aturan berhasil disimpan.') }} />}
    {history && project && <RuleHistory project={project} brand={history} onClose={() => setHistory(null)} />}
  </section>
}
