import { useCallback, useEffect, useRef, useState } from 'react'
import { Check, History, RefreshCw, Tags } from 'lucide-react'
import { api, ApiError } from './api'
import type { Role } from './api'
import type { Project, Brand } from './projects'
import { Dialog, ErrorNotice } from './ui'

type Label = 'positive'|'negative'|'neutral'|'unknown'
type Revision = {id:string;revision:number;reason:string;published_at:string;project_timezone:string}
type Assessment = {id:string;version:number;label:Label;method:'imported'|'manual';actor:string|null;confidence:number|null;language:string|null;source_id:string;batch_id:string;assessed_at:string;mention_version_id:string}
type Item = {mention_id:string;mention_version_id:string;mention_version:number;text:string;published_at:string;source_id:string;source_name:string;batch_id:string;assessment:Assessment;association_set_id:string;association_revision:number;brands:{brand_id:string;brand_name:string;rule_version:number;method:string}[]}
type Review = {dataset_revision:Revision|null;items:Item[];next_after:string|null;legacy_bootstrap_required:boolean}
type Mutation = {changed:boolean;dataset_revision:Revision|null}
const labels: Record<Label,string> = {positive:'Positif',negative:'Negatif',neutral:'Netral',unknown:'Belum diketahui'}
const method = (value:string) => value==='imported'?'Label dari CSV':'Koreksi manual'
const time = (value:string) => new Date(value).toISOString().replace('T',' ').slice(0,19)+' UTC'

export function ReviewPage({project,role}:{project:Project;role:Role}) {
  const base=`/v1/projects/${project.id}`
  const [view,setView]=useState<Review|null>(null), [revisions,setRevisions]=useState<Revision[]>([])
  const [selected,setSelected]=useState(''), [brands,setBrands]=useState<Brand[]>([])
  const [loading,setLoading]=useState(true), [error,setError]=useState<ApiError|null>(null), [notice,setNotice]=useState('')
  const [edit,setEdit]=useState<Item|null>(null), [history,setHistory]=useState<Item|null>(null), [association,setAssociation]=useState<Item|null>(null)
  const [bootstrap,setBootstrap]=useState(false), [pending,setPending]=useState(false)
  const request=useRef(0), alive=useRef(true)
  useEffect(()=>{alive.current=true;return()=>{alive.current=false;++request.current}},[])
  const load=useCallback(async(revision='')=>{
    const serial=++request.current
    setLoading(true);setError(null);setView(null)
    try {
      const [data,rs,bs]=await Promise.all([api<Review>(base+'/review-mentions'+(revision?'?revision_id='+revision:'')),api<Revision[]>(base+'/dataset-revisions'),api<Brand[]>(base+'/brands')])
      if(alive.current&&serial===request.current){setView(data);setRevisions(rs);setBrands(bs)}
    }catch(e){if(alive.current&&serial===request.current)setError(e as ApiError)}
    finally{if(alive.current&&serial===request.current)setLoading(false)}
  },[base])
  useEffect(()=>{void load()},[load])
  async function saved(result:Mutation){setEdit(null);setAssociation(null);setSelected('');setNotice(result.changed?'Perubahan diterbitkan ke revisi dataset baru.':'Tidak ada perubahan; revisi dataset tetap sama.');await load()}
  async function more(){
    if(!view?.next_after||!view.dataset_revision)return
    const serial=request.current
    try{const data=await api<Review>(`${base}/review-mentions?revision_id=${view.dataset_revision.id}&after=${view.next_after}`);if(alive.current&&serial===request.current)setView(old=>old?{...data,items:[...old.items,...data.items]}:data)}
    catch(e){if(alive.current)setError(e as ApiError)}
  }
  async function older(){
    const last=revisions[revisions.length-1];if(!last)return
    try{const data=await api<Revision[]>(base+'/dataset-revisions?before='+last.revision);if(alive.current)setRevisions(old=>[...old,...data])}
    catch(e){if(alive.current)setError(e as ApiError)}
  }
  async function initialize(){
    setPending(true)
    try{await api(base+'/dataset-revisions/bootstrap',{method:'POST',body:JSON.stringify({confirmed:true})});if(alive.current){setBootstrap(false);setNotice('Provenance data M03 diinisialisasi secara eksplisit.');await load()}}
    catch(e){if(alive.current)setError(e as ApiError)}finally{if(alive.current)setPending(false)}
  }
  const historical=!!selected && selected!==revisions[0]?.id
  const writer=role!=='viewer'&&!historical
  return <section className="review-page">
    <div className="section-title"><div><h2>Tinjauan sentimen & brand</h2><p>Label, sumber, versi konten, dan aturan yang dapat ditelusuri.</p><p>Daftar ini mencakup seluruh mention dalam proyek.</p></div><button className="secondary-button" onClick={()=>{setNotice('');void load(selected)}}><RefreshCw size={15}/>Muat ulang tinjauan</button></div>
    {notice&&<div className="success-notice" role="status"><Check size={16}/>{notice}</div>}
    {error&&<ErrorNotice error={error} onRetry={()=>void load(selected)}/>}
    {loading?<div className="loading-panel" role="status">Memuat provenance dan revisi dataset…</div>:view&&<>
      <div className="panel revision-panel"><h3>Revisi dataset</h3>{view.dataset_revision?<><strong data-testid="dataset-revision">Revisi {view.dataset_revision.revision}</strong><p>Terbit {time(view.dataset_revision.published_at)} · Zona proyek saat terbit: {view.dataset_revision.project_timezone}</p><label>Lihat revisi<select aria-label="Lihat revisi" value={selected} onChange={e=>{setSelected(e.target.value);setNotice('');void load(e.target.value)}}><option value="">Revisi terbaru</option>{revisions.map(r=><option key={r.id} value={r.id}>Revisi {r.revision} · {time(r.published_at)}</option>)}</select></label>{revisions.length>=50&&<button className="text-button" onClick={()=>void older()}>Muat revisi lebih lama</button>}</>:<p>Belum ada revisi dataset.</p>}<p>Manifest versi data, bukan snapshot analitik. Grafik dan agregasi belum tersedia.</p></div>
      {historical&&<div className="role-notice">Anda melihat revisi historis yang immutable. Koreksi hanya tersedia pada revisi terbaru.</div>}
      {role==='viewer'&&<div className="role-notice">Akses Pembaca: Anda dapat melihat provenance dan riwayat, tanpa mengubah penilaian atau asosiasi.</div>}
      {view.legacy_bootstrap_required?<div className="panel"><h3>Data M03 memerlukan inisialisasi</h3><p>Belum ada histori M04 untuk data ini. Inisialisasi akan memakai konten head dan aturan brand saat ini, tanpa mengarang revisi historis.</p>{role!=='viewer'&&<button className="primary-button" onClick={()=>setBootstrap(true)}>Inisialisasi provenance M03</button>}</div>:!view.items.length?<div className="panel review-empty"><h3>Belum ada mention untuk ditinjau</h3><p>Impor CSV pada Sumber data. Tidak ada label, confidence, atau mention contoh yang ditambahkan.</p></div>:<div className="review-items">{view.items.map(item=><article className="panel mention-review" key={item.mention_id}>
        <div className="mention-review-top"><span className={`sentiment-label label-${item.assessment.label}`}>{labels[item.assessment.label]}</span><span>{method(item.assessment.method)} · Penilaian v{item.assessment.version}</span></div>
        <p className="mention-text">{item.text}</p><p className="field-help">Terbit {time(item.published_at)} · Konten v{item.mention_version}</p>
        <dl className="provenance-details"><div><dt>Sumber</dt><dd>{item.source_name}</dd></div><div><dt>Confidence</dt><dd>{item.assessment.confidence===null?'Tidak tersedia':item.assessment.confidence}</dd></div><div><dt>Bahasa</dt><dd>{item.assessment.language??'Tidak tersedia'}</dd></div><div><dt>Dinilai</dt><dd>{time(item.assessment.assessed_at)}</dd></div></dl>
        <details><summary>Lineage sumber dan penilaian</summary><dl className="lineage-details"><dt>Batch impor</dt><dd>{item.batch_id}</dd><dt>Versi mention</dt><dd>{item.mention_version_id}</dd><dt>Assessment</dt><dd>{item.assessment.id}</dd><dt>Aktor manual</dt><dd>{item.assessment.actor??'Tidak berlaku (label CSV)'}</dd></dl></details>
        <div className="review-brand-list"><strong>Asosiasi brand · revisi {item.association_revision}</strong>{!item.brands.length?<p>Belum terkait brand.</p>:<ul>{item.brands.map(b=><li key={b.brand_id}>{b.brand_name} · Aturan v{b.rule_version} · {b.method==='literal_tokens'?'Token literal':'Penetapan dikonfirmasi'}</li>)}</ul>}</div>
        <div className="review-actions">{writer&&<><button className="secondary-button" onClick={()=>setEdit(item)}>Koreksi sentimen</button><button className="secondary-button" onClick={()=>setAssociation(item)}><Tags size={15}/>Tinjau asosiasi brand</button></>}<button className="text-button" onClick={()=>setHistory(item)}><History size={15}/>Riwayat penilaian</button></div>
      </article>)}</div>}
      {view.next_after&&<button className="secondary-button" onClick={()=>void more()}>Muat mention berikutnya</button>}
    </>}
    {edit&&<SentimentForm item={edit} onClose={()=>setEdit(null)} onSaved={saved}/>}
    {association&&<AssociationForm item={association} brands={brands} onClose={()=>setAssociation(null)} onSaved={saved}/>}
    {history&&<AssessmentHistory item={history} onClose={()=>setHistory(null)}/>}
    {bootstrap&&<Dialog title="Inisialisasi provenance M03" onClose={()=>{if(!pending)setBootstrap(false)}}><p>Konfirmasi evaluasi konten head data M03 menggunakan aturan brand saat ini. Riwayat M03 asli tidak diubah. Ini bukan real-data acceptance M00.</p>{error&&<ErrorNotice error={error}/>}<div className="dialog-actions"><button className="secondary-button" disabled={pending} onClick={()=>setBootstrap(false)}>Batal</button><button className="primary-button" disabled={pending} onClick={()=>void initialize()}>Konfirmasi inisialisasi</button></div></Dialog>}
  </section>
}

function SentimentForm({item,onClose,onSaved}:{item:Item;onClose:()=>void;onSaved:(result:Mutation)=>Promise<void>}){
  const [label,setLabel]=useState<Label>(item.assessment.label),[pending,setPending]=useState(false),[error,setError]=useState<ApiError|null>(null)
  const key=useRef(crypto.randomUUID())
  async function submit(){setPending(true);setError(null);try{await onSaved(await api<Mutation>(`/v1/mentions/${item.mention_id}/sentiment-assessments`,{method:'POST',headers:{'Idempotency-Key':key.current},body:JSON.stringify({mention_version_id:item.mention_version_id,label,method:'manual',expected_assessment_version:item.assessment.version})}))}catch(e){setError(e as ApiError)}finally{setPending(false)}}
  return <Dialog title="Koreksi sentimen" onClose={()=>{if(!pending)onClose()}}><p>Koreksi manual menyimpan penilaian baru, aktor, dan waktu. Label dari CSV dan revisi lama tetap dapat ditelusuri.</p><label>Label sentimen<select aria-label="Label sentimen" value={label} disabled={pending} onChange={e=>{setLabel(e.target.value as Label);key.current=crypto.randomUUID()}}>{Object.entries(labels).map(([v,l])=><option key={v} value={v}>{l}</option>)}</select></label><p>Konten v{item.mention_version} · Penilaian awal v{item.assessment.version}. Tidak memakai model AI.</p>{error&&<ErrorNotice error={error}/>} {error?.status===409&&<p role="alert">Tutup form dan muat ulang tinjauan sebelum mengoreksi kembali.</p>}<div className="dialog-actions"><button className="secondary-button" disabled={pending} onClick={onClose}>Batal</button><button className="primary-button" disabled={pending||error?.status===409} onClick={()=>void submit()}>{pending?'Menyimpan…':'Simpan koreksi manual'}</button></div></Dialog>
}

function AssociationForm({item,brands,onClose,onSaved}:{item:Item;brands:Brand[];onClose:()=>void;onSaved:(result:Mutation)=>Promise<void>}){
  const [confirmed,setConfirmed]=useState(item.brands.filter(b=>b.method==='confirmed_assignment'&&brands.some(x=>x.id===b.brand_id&&x.current_rule.match_mode==='confirmed_assignment')).map(b=>b.brand_id))
  const [pending,setPending]=useState(false),[error,setError]=useState<ApiError|null>(null), key=useRef(crypto.randomUUID())
  async function submit(){setPending(true);try{await onSaved(await api<Mutation>(`/v1/mentions/${item.mention_id}/brand-associations`,{method:'POST',headers:{'Idempotency-Key':key.current},body:JSON.stringify({mention_version_id:item.mention_version_id,expected_association_revision:item.association_revision,expected_rules:Object.fromEntries(brands.map(b=>[b.id,b.current_rule_version])),confirmed_brand_ids:confirmed})}))}catch(e){setError(e as ApiError)}finally{setPending(false)}}
  return <Dialog title="Tinjau asosiasi brand" onClose={()=>{if(!pending)onClose()}}><p>Konfirmasi ini mengevaluasi ulang mention dengan aturan brand saat ini. Hasil akan menjadi set asosiasi dan revisi dataset baru bila berubah; histori tetap.</p><ul>{brands.filter(b=>b.current_rule.match_mode==='literal_tokens').map(b=><li key={b.id}>{b.name} · Token literal · Aturan v{b.current_rule_version}</li>)}</ul>{brands.filter(b=>b.current_rule.match_mode==='confirmed_assignment').map(b=><label className="confirmed-brand" key={b.id}><input type="checkbox" disabled={pending} checked={confirmed.includes(b.id)} onChange={e=>{setConfirmed(old=>e.target.checked?[...old,b.id]:old.filter(id=>id!==b.id));key.current=crypto.randomUUID()}}/>{b.name} · Aturan v{b.current_rule_version}</label>)}<p>Penetapan manual tidak diterapkan otomatis pada versi konten baru.</p>{error&&<ErrorNotice error={error}/>} {error?.status===409&&<p role="alert">Aturan/asosiasi telah berubah. Tutup form dan muat ulang tinjauan.</p>}<div className="dialog-actions"><button className="secondary-button" disabled={pending} onClick={onClose}>Batal</button><button className="primary-button" disabled={pending||error?.status===409} onClick={()=>void submit()}>Konfirmasi evaluasi & penetapan</button></div></Dialog>
}

function AssessmentHistory({item,onClose}:{item:Item;onClose:()=>void}){
  const [rows,setRows]=useState<Assessment[]>([]),[loading,setLoading]=useState(true),[error,setError]=useState<ApiError|null>(null)
  const [more,setMore]=useState(false)
  const path=`/v1/mentions/${item.mention_id}/sentiment-assessments?mention_version_id=${item.mention_version_id}`
  useEffect(()=>{const a=new AbortController();void api<Assessment[]>(path,{signal:a.signal}).then(data=>{if(!a.signal.aborted){setRows(data);setMore(data.length===50)}}).catch((e:ApiError)=>{if(!a.signal.aborted)setError(e)}).finally(()=>{if(!a.signal.aborted)setLoading(false)});return()=>a.abort()},[path])
  async function next(){try{const data=await api<Assessment[]>(path+'&before_version='+rows[rows.length-1].version);setRows(old=>[...old,...data]);setMore(data.length===50)}catch(e){setError(e as ApiError)}}
  return <Dialog title="Riwayat penilaian" onClose={onClose}><p>Histori immutable untuk konten v{item.mention_version}. Penilaian yang dipin oleh revisi yang sedang dilihat: v{item.assessment.version}.</p>{loading&&<p role="status">Memuat riwayat…</p>}{error&&<ErrorNotice error={error}/>}<ol className="assessment-history">{rows.map(a=><li key={a.id}><strong>Penilaian v{a.version} · {labels[a.label]}</strong><span>{method(a.method)} · {time(a.assessed_at)}</span><small>Confidence {a.confidence??'tidak tersedia'} · Aktor {a.actor??'tidak berlaku'}</small></li>)}</ol>{more&&<button className="secondary-button" onClick={()=>void next()}>Muat riwayat lebih lama</button>}</Dialog>
}
