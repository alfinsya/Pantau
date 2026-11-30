import { SnapshotPanel } from './snapshots'
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react'
import type { FormEvent } from 'react'
import { matchPath, useLocation, useNavigate } from 'react-router-dom'
import { motion } from 'motion/react'
import {
  Activity, ArrowDownToLine, ArrowRight, BookOpen, ChartNoAxesCombined, Check,
  ChevronDown, ChevronRight, CircleAlert, Database, FileText, FolderOpen, Globe2,
  LayoutDashboard, LoaderCircle, LockKeyhole, LogOut, Menu, MessageSquareText,
  Plus, Radar, RefreshCw, ShieldCheck, Sparkles, Users,
} from 'lucide-react'
import { api, ApiError, roleLabels } from './api'
import type { Identity, Workspace } from './api'
import { Dialog, ErrorNotice } from './ui'
import { ProjectManager, useProjects } from './projects'
import { ImportPage, useImportDataStatus } from './imports'
import { ReviewPage } from './reviews'
import { SettingsPage } from './settings'
import { NewsSearch } from './news_search'
const SentimentReal = lazy(() => import('./sentiment_real').then(module => ({ default: module.SentimentReal })))
const V2App = lazy(() => import('./v2_app').then(module => ({default:module.V2App})))
const AccountAccess = lazy(() => import('./account_access').then(module => ({default:module.AccountAccess})))
const ResetPassword = lazy(() => import('./account_access').then(module => ({default:module.ResetPassword})))
const ChangePassword = lazy(() => import('./account_access').then(module => ({default:module.ChangePassword})))

const Landing = lazy(() => import('./landing').then(module => ({default: module.Landing})))
const MarketingPage = lazy(() => import('./marketing').then(module => ({default: module.MarketingPage})))

const navigation = [
  { label: 'Ringkasan', icon: LayoutDashboard, page: 'overview' },
  { label: 'Analisis sentimen', icon: ChartNoAxesCombined, page: 'sentiment' },
  { label: 'Cari berita', icon: Radar, page: 'news' },
  { label: 'Proyek & brand', icon: FolderOpen, page: 'projects' },
  { label: 'Tinjauan mention', icon: MessageSquareText, page: 'review' },
  { label: 'Sumber data', icon: Database, page: 'sources' },
  { label: 'Laporan', icon: FileText, page: 'reports' },
  { label: 'Kompetitor', icon: Users, page: undefined },
  { label: 'Insight AI', icon: Sparkles, page: undefined },
  { label: 'Pengaturan', icon: ShieldCheck, page: 'settings' },
]

function Brandmark() {
  return <div className="brandmark"><span className="brand-symbol"><Radar size={25} /></span>
    <span>pantau<span className="brand-dot">.</span></span></div>
}

function Login({ onLogin }: { onLogin: (identity: Identity) => void }) {
  const [code, setCode] = useState(''), [pending, setPending] = useState(false)
  const [error, setError] = useState<ApiError | null>(null)
  const [development, Development] = useState<boolean|null>(null)
  useEffect(()=>{const c=new AbortController();api<{development_access:boolean}>('/v1/public/runtime',{signal:c.signal}).then(r=>Development(r.development_access)).catch(()=>Development(false));return()=>c.abort()},[])
  async function submit(event: FormEvent) {
    event.preventDefault(); setPending(true); setError(null)
    try { const identity = await api<Identity>('/v1/dev/session', {method:'POST',body:JSON.stringify({access_code:code.trim()})}); setCode(''); onLogin(identity) }
    catch(cause) {setError(cause as ApiError)} finally {setPending(false)}
  }
  if(development===null)return <p role="status">Memeriksa akses pengembangan...</p>
  if(!development)return <Suspense fallback={<p>Memuat login...</p>}><AccountAccess onLogin={onLogin}/></Suspense>
  return <main className="login-page"><section className="login-story"><Brandmark/><span className="eyebrow">PENGEMBANGAN LOKAL</span><h1>Akses lingkungan<br/><em>pengembangan.</em></h1><p>Identitas dan membership existing tetap dipertahankan.</p></section><section className="login-form-panel"><div className="login-form-card"><a href="/login">Masuk dengan akun Pantau</a><h2>Akses pengembang lokal</h2><form onSubmit={submit}><label htmlFor="access-code">Kode akses pengembangan</label><input id="access-code" type="password" autoComplete="off" value={code} required minLength={20} maxLength={200} onChange={e=>setCode(e.target.value)}/>{error&&<ErrorNotice error={error}/>}<button className="primary-button login-submit" disabled={pending||code.trim().length<20}>{pending?'Memproses...':'Buka ruang kerja'}</button></form><div className="local-note"><LockKeyhole size={18}/><span>Khusus lokal. Akun pengguna dikelola oleh Admin.</span></div></div></section></main>
}

function ImportGuide({ onClose }: { onClose: () => void }) {
  return <Dialog title="Persiapan dataset CSV" onClose={onClose}>
    <p className="dialog-intro">Mulai dari data yang Anda miliki dan berhak Anda gunakan. Pilih proyek, buka Sumber data, lalu jalankan preview sebelum mengonfirmasi impor CSV.</p>
    <div className="guide-step"><span>01</span><div><strong>Siapkan kolom wajib</strong>
      <p><code>text</code>, <code>published_at</code>, serta <code>external_id</code> atau <code>canonical_url</code>.</p></div></div>
    <div className="guide-step"><span>02</span><div><strong>Pastikan waktu tidak ambigu</strong>
      <p>Gunakan timestamp ISO 8601 dengan offset, misalnya akhiran <code>+07:00</code> atau <code>Z</code>. Timezone import harus dikonfirmasi bila offset tidak ada.</p></div></div>
    <div className="guide-step"><span>03</span><div><strong>Konfirmasi hak penggunaan</strong>
      <p>Sumber, hak pemrosesan dan kebijakan retensi perlu dipastikan sebelum UAT data nyata.</p></div></div>
    <a className="primary-button template-download" href="/mentions_template.csv" download="mentions_template.csv">
      <ArrowDownToLine size={17} /> Unduh template header CSV</a>
    <p className="field-help">Template hanya berisi nama kolom, tanpa mention atau angka contoh.</p>
  </Dialog>
}

function WorkspaceDialog({ onClose, onCreate }: { onClose: () => void; onCreate: (name: string) => Promise<void> }) {
  const [name, setName] = useState('')
  const [error, setError] = useState<ApiError | null>(null)
  const [pending, setPending] = useState(false)
  async function submit(event: FormEvent) {
    event.preventDefault(); setPending(true); setError(null)
    try { await onCreate(name.trim()); onClose() } catch (cause) { setError(cause as ApiError) }
    finally { setPending(false) }
  }
  return <Dialog title="Buat ruang kerja" onClose={onClose}><form onSubmit={submit}>
    <p className="dialog-intro">Ruang kerja memisahkan anggota dan akses. Membuat ruang kerja tidak menambahkan data mention.</p>
    <label htmlFor="workspace-name">Nama ruang kerja</label>
    <input id="workspace-name" value={name} onChange={(event) => setName(event.target.value)}
      required maxLength={100} placeholder="Nama ruang kerja Anda" />
    {error && <ErrorNotice error={error} />}
    <div className="dialog-actions"><button type="button" className="secondary-button" onClick={onClose}>Batal</button>
      <button className="primary-button" disabled={pending || !name.trim()}>
        {pending ? <LoaderCircle size={17} className="spin" /> : <Plus size={17} />} Buat ruang kerja</button></div>
  </form></Dialog>
}

function Dashboard({ identity, onLogout }: { identity: Identity; onLogout: () => void }) {
  const location = useLocation()
  const navigate = useNavigate()
  const route = matchPath('/app/projects/:projectId/:section?', location.pathname)
  const routeProjectId = route?.params.projectId ?? ''
  const isReview = route?.params.section === 'review'
  const isImports = route?.params.section === 'sources'
  const isReports = route?.params.section === 'reports'
  const isNews = route?.params.section === 'news'
  const isSentiment = route?.params.section === 'sentiment' || location.pathname === '/app/sentiment'
  const isSettings = location.pathname === '/app/settings'
  const isManager = location.pathname.startsWith('/app/projects') && route?.params.section !== 'overview' && !isImports && !isReview && !isReports && !isNews && !isSentiment
  const [workspaces, setWorkspaces] = useState<Workspace[]>([])
  const [selected, setSelected] = useState(new URLSearchParams(location.search).get('workspace') ?? '')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<ApiError | null>(null)
  const [guideOpen, setGuideOpen] = useState(false)
  const [createOpen, setCreateOpen] = useState(false)
  const [mobileOpen, setMobileOpen] = useState(false)
  const [notice, setNotice] = useState('')
  const requestNumber = useRef(0)
  const workspace = workspaces.find((item) => item.id === selected) ?? workspaces[0]
  const projectState = useProjects(workspace?.id ?? '', routeProjectId)
  const { project, brand } = projectState
  const dataStatus = useImportDataStatus(isImports || isReview ? '' : project?.id ?? '', location.key)
  useEffect(() => { setSelected(new URLSearchParams(location.search).get('workspace') ?? '') }, [location.search])
  function chooseProject(id: string, section = isReview ? 'review' : isImports ? 'sources' : isReports ? 'reports' : isNews ? 'news' : isSentiment ? 'sentiment' : isManager ? 'settings' : 'overview') {
    setNotice('')
    navigate(`/app/projects/${id}/${section}?workspace=${workspace?.id ?? ''}`)
  }
  function chooseWorkspace(id: string) {
    setSelected(id); setNotice(''); navigate(`/app/projects?workspace=${id}`)
  }
  const load = useCallback(async () => {
    const sequence = ++requestNumber.current
    setLoading(true); setError(null)
    try {
      const result = await api<Workspace[]>('/v1/workspaces')
      if (sequence === requestNumber.current) setWorkspaces(result)
    } catch (cause) {
      if (sequence !== requestNumber.current) return
      if (cause instanceof ApiError && cause.status === 401) onLogout()
      else setError(cause as ApiError)
    } finally { if (sequence === requestNumber.current) setLoading(false) }
  }, [onLogout])
  useEffect(() => { void load(); return () => { ++requestNumber.current } }, [load])
  async function createWorkspace(name: string) {
    const result = await api<Workspace>('/v1/workspaces', { method: 'POST', body: JSON.stringify({ name }) })
    setSelected(result.id); navigate(`/app/projects?workspace=${result.id}`); await load()
  }
  async function logout() {
    try { await api('/v1/session', { method: 'DELETE' }); onLogout() }
    catch (cause) { if (cause instanceof ApiError && cause.status === 401) onLogout(); else setError(cause as ApiError) }
  }
  const sideContent = <>
    <Brandmark />
    <div className="workspace-control"><label>Ruang kerja
      <span className="select-wrap"><select value={workspace?.id ?? ''} onChange={(event) => chooseWorkspace(event.target.value)}
        disabled={loading || !workspaces.length}>
        {!workspaces.length && <option value="">Belum ada ruang kerja</option>}
        {workspaces.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select><ChevronDown size={15} aria-hidden="true" /></span></label>
      <button className="workspace-add" onClick={() => setCreateOpen(true)} disabled={loading || !!error}>
        <Plus size={14} /> Buat ruang kerja</button>
    </div>
    <span className="nav-label">ANALITIK</span>
    <nav aria-label="Navigasi utama">{navigation.filter(item=>item.page).map((item) => {
      const active = item.page === (isSettings ? 'settings' : isReview ? 'review' : isImports ? 'sources' : isReports ? 'reports' : isNews ? 'news' : isSentiment ? 'sentiment' : isManager ? 'projects' : 'overview')
      return <button key={item.label} className={`nav-item ${active ? 'active' : ''}`} disabled={!item.page || ((item.page==='sources'||item.page==='review'||item.page==='reports'||item.page==='news') && !project)}
        aria-current={active ? 'page' : undefined} title={item.page ? undefined : 'Belum tersedia pada tahap ini'}
        onClick={() => { setMobileOpen(false); setNotice(''); if (item.page === 'sentiment') navigate(`/app/sentiment?workspace=${workspace?.id ?? ''}`); else if (item.page === 'projects') navigate(`/app/projects?workspace=${workspace?.id ?? ''}`); else if (item.page === 'settings') navigate(`/app/settings?workspace=${workspace?.id ?? ''}`); else if (project) chooseProject(project.id, item.page==='review' ? 'review' : item.page==='sources' ? 'sources' : item.page==='reports' ? 'reports' : item.page==='news' ? 'news' : item.page==='sentiment' ? 'sentiment' : 'overview'); else navigate('/') }}>
        <item.icon size={19} /><span>{item.label}</span>{!item.page && <span className="nav-soon">Nanti</span>}</button>
    })}</nav>
    <div className="sidebar-bottom"><div className="source-mode"><span className="mode-icon"><Database size={19} /></span>
      <strong>Data milik Anda</strong><p>Analitik proyek menggunakan data yang dipin dan dapat ditelusuri.</p>
      <button onClick={() => { setMobileOpen(false); setGuideOpen(true) }}>Lihat panduan <ArrowRight size={14} /></button></div>
      <div className="local-status"><span className="status-dot" /> Pengembangan lokal</div>
    </div>
  </>
  return <div className="application">
    <a className="skip-link" href="#main-content">Lewati ke konten utama</a>
    <aside className="sidebar">{sideContent}</aside>
    {mobileOpen && <Dialog title="Menu navigasi" onClose={() => setMobileOpen(false)}>
      <div className="mobile-sidebar">{sideContent}</div></Dialog>}
    <div className="main-layout"><header className="topbar">
      <div className="topbar-leading"><button className="icon-button mobile-toggle" aria-label="Buka menu navigasi"
        onClick={() => setMobileOpen(true)}><Menu size={21} /></button>
        <span className="breadcrumb">Ruang kerja <ChevronRight size={13} /><strong>{isSettings ? 'Pengaturan' : isReview ? 'Tinjauan mention' : isImports ? 'Sumber & impor' : isReports ? 'Laporan' : isNews ? 'Cari berita' : isSentiment ? 'Analisis sentimen' : isManager ? 'Proyek & brand' : 'Ringkasan'}</strong></span></div>
      <div className="topbar-trailing"><span className="local-badge">MODE LOKAL</span>
        <span className="profile-avatar">{identity.display_name.slice(0, 1).toLocaleUpperCase('id-ID')}</span>
        <div className="profile-name"><strong>{identity.display_name}</strong><span>{workspace ? roleLabels[workspace.role] : 'Pengembang lokal'}</span></div>
        <button className="icon-button" aria-label="Keluar dari sesi lokal" onClick={() => void logout()}><LogOut size={17} /></button></div>
    </header>
    <main id="main-content" className="main-content" tabIndex={-1}>
      <div className="page-heading"><div><div className="eyebrow dark">RUANG UNTUK MEMAHAMI BRAND ANDA</div>
        <h1>{isSettings ? 'Pengaturan' : isReview ? 'Tinjauan mention' : isImports ? 'Sumber & impor' : isReports ? 'Laporan' : isNews ? 'Cari berita' : isSentiment ? 'Analisis sentimen' : isManager ? 'Proyek & brand' : project?.name ?? 'Ringkasan analitik'}<span className="heading-dot">.</span></h1>
        <p>{isManager ? 'Atur proyek, timezone, brand, dan histori pencocokan.' : project ? `${brand?.name ?? 'Belum ada brand'} · ${project.timezone}` : 'Kenali percakapan, pahami sentimen, dan temukan konteksnya.'}</p></div>
        <button className="secondary-button refresh-button" onClick={() => { void load(); projectState.catalog.reload(); projectState.brands.reload() }} disabled={loading}>
          <RefreshCw size={15} className={loading ? 'spin' : ''} /> Segarkan koneksi</button></div>

      {notice && <div className="success-notice" role="status"><Check size={17} />{notice}</div>}
      {error ? <ErrorNotice error={error} onRetry={() => void load()} /> : loading ?
        <div className="loading-panel" role="status"><LoaderCircle size={25} className="spin" /><span>Memuat ruang kerja…</span></div> : <>
        <div className="project-selection-bar"><label>Proyek aktif<select aria-label="Proyek aktif" value={project?.id ?? ''} disabled={projectState.catalog.loading || !projectState.catalog.data.length}
          onChange={(e) => chooseProject(e.target.value)}>{!projectState.catalog.data.length && <option value="">{projectState.catalog.loading ? 'Memuat proyek…' : 'Belum ada proyek'}</option>}
          {projectState.catalog.data.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}</select></label>
          <label>Brand aktif<select aria-label="Brand aktif" value={brand?.id ?? ''} disabled={projectState.brands.loading || !projectState.brands.data.length} onChange={(e) => projectState.selectBrand(e.target.value)}>
            {!projectState.brands.data.length && <option value="">{projectState.brands.loading ? 'Memuat brand…' : 'Belum ada brand'}</option>}
            {projectState.brands.data.map((item) => <option value={item.id} key={item.id}>{item.name}</option>)}</select></label>
          <button className="secondary-button" onClick={() => navigate(`/app/projects?workspace=${workspace?.id ?? ''}`)}><FolderOpen size={16} />Kelola proyek</button>
        </div>
        {isSentiment ? <Suspense fallback={<div role="status">Memuat analisis...</div>}>{project && workspace ? <SentimentReal key={`${workspace.id}:${project.id}:${brand?.id ?? ''}`} projectId={project.id} timezone={project.timezone} brandId={brand?.id} onOverview={() => chooseProject(project.id, 'overview')} /> : <div role="status">Pilih proyek dan snapshot yang telah diproses.</div>}</Suspense> : isNews ? project && workspace ? <NewsSearch key={`${workspace.id}:${project.id}:${brand?.id ?? ''}`} projectId={project.id} brandName={brand?.name ?? ''}/> : <div role="status">Pilih proyek untuk mencari berita.</div> : isSettings ? <SettingsPage key={workspace?.id ?? 'none'} workspace={workspace} identity={identity} onProjects={() => navigate(`/app/projects?workspace=${workspace?.id ?? ''}`)} onSources={() => project ? chooseProject(project.id, 'sources') : navigate(`/app/projects?workspace=${workspace?.id ?? ''}`)} /> : isReview ? project && workspace ? <ReviewPage key={`${workspace.id}:${project.id}`} project={project} role={workspace.role}/> : <div role="status">{projectState.catalog.loading?'Memuat proyek...' :'Proyek tidak ditemukan pada ruang kerja aktif.'}</div> : isImports ? project && workspace ? <ImportPage key={`${workspace.id}:${project.id}`} project={project} role={workspace.role}/> : projectState.catalog.error ? <ErrorNotice error={projectState.catalog.error} onRetry={projectState.catalog.reload}/> : <div role="status">{projectState.catalog.loading?'Memuat proyek…':'Proyek tidak ditemukan pada ruang kerja aktif.'}</div> : isManager ? <ProjectManager key={`${workspace?.id}:${routeProjectId}`} workspace={workspace} state={projectState} routeProjectId={routeProjectId} onChoose={(id) => chooseProject(id, 'settings')} onOverview={() => project && chooseProject(project.id, 'overview')} onNotice={setNotice} /> : projectState.catalog.error ? <ErrorNotice error={projectState.catalog.error} onRetry={projectState.catalog.reload} /> : projectState.catalog.loading ? <div className="loading-panel" role="status">Memuat proyek…</div> : routeProjectId && !project ? <div role="alert" className="error-notice">Proyek tidak ditemukan pada ruang kerja aktif.</div> : <>
        {dataStatus.error && <ErrorNotice error={dataStatus.error}/>}
        {projectState.brands.error && <ErrorNotice error={projectState.brands.error} onRetry={projectState.brands.reload} />}
        <div className="context-strip"><div><span className="context-icon"><FolderOpen size={18} /></span><div>
          <small>RUANG KERJA</small><strong>{workspace?.name ?? 'Belum dipilih'}</strong></div></div>
          <span className="context-divider" /><div><div><small>PROYEK & BRAND</small><span data-testid="project-brand-context">{project ? `${project.name} · ${brand?.name ?? 'Belum ada brand'}` : 'Belum tersedia'}</span></div></div>
          
        </div>

        {isReports && <div className="panel"><h2>Susun laporan dari snapshot</h2><p>Pilih snapshot tersimpan di bawah. Jika belum ada snapshot, impor data CSV berizin dan buat snapshot terlebih dahulu.</p></div>}
        {!isReports && project && <button className="secondary-button" onClick={() => chooseProject(project.id, 'reports')}>Buat atau buka laporan</button>}
        {project && workspace && !projectState.brands.loading && <SnapshotPanel key={`${workspace.id}:${project.id}:${brand?.id ?? ""}:${isReports}`} projectId={project.id} timezone={project.timezone} brandId={brand?.id} role={workspace.role} />}

        {!isReports && <><motion.section className="getting-started" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: 0.2 }}>
          <div className="empty-visual" aria-hidden="true"><div className="visual-grid" /><span className="visual-node node-a"><MessageSquareText size={19} /></span>
            <span className="visual-node node-b"><FileText size={19} /></span><span className="visual-center"><Database size={32} /></span></div>
          <div className="empty-copy"><span className="badge">MULAI DARI DATA ANDA</span>
            <h2>Analitik yang bermakna,<br />dimulai dari sumber yang jelas.</h2>
            <p>{dataStatus.error ? 'Status dataset belum dapat diperiksa. Coba segarkan koneksi.' : project && !dataStatus.data ? 'Memeriksa status dataset proyek…' : dataStatus.data?.has_imported_data ? 'Data impor tersimpan. Terapkan filter untuk menghitung snapshot dari revisi yang dipilih.' : 'Belum ada data mention. Import dataset CSV untuk mulai menganalisis performa brand Anda.'}</p>
            <div className="empty-actions"><button className="primary-button" onClick={() => setGuideOpen(true)}>
              <BookOpen size={17} /> Panduan import CSV <ArrowRight size={16} /></button>
              {project && <button className="secondary-button" onClick={()=>chooseProject(project.id,'sources')}>Buka impor CSV <ArrowRight size={16}/></button>}
              {!workspace && <button className="text-button" onClick={() => setCreateOpen(true)}>Buat ruang kerja <Plus size={16} /></button>}
            </div><small>Impor CSV dan analitik snapshot menggunakan data yang Anda sediakan.</small></div>
        </motion.section>

        <div className="section-title"><div><h2>Siapkan analisis pertama Anda</h2><p>Data transparan di setiap langkah.</p></div><span className="outline-badge">FONDASI AWAL</span></div>
        <div className="steps-grid">
          <div className={`setup-card ${workspace ? 'done' : ''}`}><span className="step-number">{workspace ? <Check size={17} /> : '01'}</span>
            <h3>Ruang kerja yang terpisah</h3><p>Atur akses Pemilik, Analis, dan Pembaca dengan batas data yang jelas.</p>
            {workspace ? <span className="step-caption">Ruang kerja tersedia</span> : <button onClick={() => setCreateOpen(true)}>Buat ruang kerja <ArrowRight size={15} /></button>}</div>
          <div className="setup-card"><span className="step-number">02</span><h3>Dataset yang Anda percaya</h3>
            <p>Siapkan CSV beserta sumber, periode, dan hak penggunaannya.</p><button onClick={() => setGuideOpen(true)}>Pelajari format CSV <ArrowRight size={15} /></button></div>
          <div className="setup-card"><span className="step-number">03</span><h3>Hasil yang bisa ditelusuri</h3>
            <p>Snapshot akan menghubungkan metrik, mention, dan laporan pada data yang sama.</p><span className="step-caption">Tersedia setelah pipeline selesai</span></div>
        </div>

        {!isReports && !dataStatus.data?.has_imported_data && <div className="panels-grid"><section className="panel trend-panel"><div className="panel-title"><h2><ChartNoAxesCombined size={18} /> Tren mention</h2><span className="muted-tag">Harian</span></div>
          <div className="chart-empty"><ChartNoAxesCombined size={33} strokeWidth={1.2} /><strong>Grafik menunggu data</strong>
            <p>Tren harian akan tampil setelah snapshot berhasil diproses.</p></div>
          <div className="panel-foot"><Globe2 size={14} />{project ? `Timezone proyek: ${project.timezone}` : 'Timezone default: Asia/Jakarta · Belum ada proyek'}</div></section>
          <section className="panel quality-panel"><div className="panel-title"><h2><ShieldCheck size={18} /> Kualitas & cakupan</h2></div>
            <dl><div><dt>Revisi dataset</dt><dd>{dataStatus.data?.dataset_revision ? `Revisi ${dataStatus.data.dataset_revision}` : 'Belum tersedia'}</dd></div><div><dt>Import terakhir</dt><dd>{dataStatus.data?.last_import_at ? new Date(dataStatus.data.last_import_at).toISOString().replace('T',' ').slice(0,19)+' UTC' : 'Belum tersedia'}</dd></div>
              <div><dt>Sumber terhubung</dt><dd>Belum tersedia</dd></div><div><dt>Provenance metrik</dt><dd>Menunggu snapshot</dd></div></dl>
            <p className="quality-note"><CircleAlert size={15} /> Kualitas dan cakupan analitik belum diverifikasi.</p></section></div>}
        <section className="ai-boundary"><span className="ai-icon"><Sparkles size={23} /></span><div><h2>Insight AI dengan bukti yang jelas</h2>
          <p>Belum tersedia. Provider, model, dan evaluasi akan ditetapkan pada tahap berikutnya.</p></div><span className="outline-badge">TAHAP P1</span></section></>}
      </>}
      </>}
      <footer className="page-footer"><span><Activity size={13} /> Pantau · Data yang jelas, keputusan yang terarah.</span>
        <span>Lingkungan lokal · Belum untuk produksi</span></footer>
    </main></div>
    {guideOpen && <ImportGuide onClose={() => setGuideOpen(false)} />}
    {createOpen && <WorkspaceDialog onClose={() => setCreateOpen(false)} onCreate={createWorkspace} />}
  </div>
}

export default function App() {
  const location = useLocation()
  const [identity, setIdentity] = useState<Identity | null>(null)
  const [checking, setChecking] = useState(true)
  const [error, setError] = useState<ApiError | null>(null)
  const logout = useCallback(() => setIdentity(null), [])
  const check = useCallback(async (signal?: AbortSignal) => {
    setChecking(true); setError(null)
    try { setIdentity(await api<Identity>('/v1/session', { signal })) }
    catch (cause) {
      if (cause instanceof DOMException && cause.name === 'AbortError') return
      if (!(cause instanceof ApiError) || cause.status !== 401) setError(cause as ApiError)
    } finally { if (!signal?.aborted) setChecking(false) }
  }, [])
  useEffect(() => { const control = new AbortController(); void check(control.signal); return () => control.abort() }, [check])
  if (["/", "/tentang-pantau", "/home"].includes(location.pathname)) return <Suspense fallback={<p role="status">Memuat halaman...</p>}><Landing /></Suspense>
  if (["/fitur", "/solusi", "/tentang", "/harga", "/kontak"].includes(location.pathname)) return <Suspense fallback={<p role="status">Memuat halaman...</p>}><MarketingPage /></Suspense>
  if (checking) return <div className="boot-state" role="status"><Radar size={36} /><span>Memeriksa sesi lokal…</span></div>
  if (location.pathname === '/reset-password') return <Suspense fallback={<p>Memuat pemulihan...</p>}><ResetPassword onChanged={logout}/></Suspense>
  if (error && location.pathname === '/login') return <main className="boot-state"><Brandmark /><ErrorNotice error={error} onRetry={() => void check()} /></main>
  if (!identity) return location.pathname === '/dev-login' ? <Login onLogin={setIdentity}/> : <Suspense fallback={<p>Memuat login...</p>}><AccountAccess onLogin={setIdentity}/></Suspense>
  if (identity.must_change_password || location.pathname === '/account/password') return <Suspense fallback={<p>Memuat akun...</p>}><ChangePassword onChanged={logout}/></Suspense>
  if (location.pathname.startsWith('/app/v2') || ['/app','/login'].includes(location.pathname)) return <Suspense fallback={<p>Memuat Pantau V2...</p>}><V2App identity={identity} onLogout={logout}/></Suspense>
  return <Dashboard identity={identity} onLogout={logout}/>
}
