import { AnalyticsBlock } from './analytics'
import { SnapshotFeed } from './feed'
import {useEffect,useRef,useState,type FormEvent} from 'react'
import {api,ApiError,type Role} from './api'

type Block = 'overview'|'trend'|'sentiment'|'sources'|'mentions'|'coverage'
type Report = {id:string;revision:number;title:string;snapshot_id:string;blocks:Block[]}
type Summary = {id:string;title:string;current_revision:number;snapshot_id:string}
const labels:Record<Block,string>={overview:'Ringkasan',trend:'Tren',sentiment:'Sentimen',sources:'Sumber',mentions:'Mention',coverage:'Cakupan'}
const types=Object.keys(labels) as Block[]
export function ReportBuilderDraft({projectId,snapshotId,available,coverage,timezone,role}:{projectId:string;snapshotId:string;available:string[];coverage:{id:string;name:string}[];timezone:string;role:Role}){
 const [title,T]=useState(''),[blocks,B]=useState<Block[]>([]),[report,R]=useState<Report|null>(null)
 const [history,H]=useState<{revision:number;title:string}[]>([])
 const [list,L]=useState<Summary[]>([]),[error,E]=useState(''),[notice,N]=useState(''),[busy,S]=useState(false)
 const [savedSnapshot,SS]=useState(snapshotId)
 const [opening,O]=useState(false)
 const selection=useRef(0)
 const pending=useRef<{fingerprint:string;key:string}|null>(null)
 useEffect(()=>()=>{selection.current++},[projectId])
 async function load(){try{L(await api<Summary[]>(`/v1/projects/${projectId}/reports`))}catch{E('Daftar laporan belum dapat dimuat.')}}
 useEffect(()=>{void load()},[projectId])
 async function open(id:string,revision?:number){
  const current=++selection.current
  O(true)
  try{
   const [r,revisions]=await Promise.all([api<Report>(`/v1/reports/${id}${revision?`?revision=${revision}`:''}`),api<{revision:number;title:string}[]>(`/v1/reports/${id}/revisions`)])
   if(current!==selection.current)return
   R(r);T(r.title);B(r.blocks);SS(r.snapshot_id);H(revisions);E('');N(revision?'Revisi historis dibuka. Simpan hanya dapat dilakukan dari versi terbaru.':'Laporan dibuka.')
  }catch{if(current===selection.current)E('Laporan belum dapat dibuka.')}finally{if(current===selection.current)O(false)}
 }
 function toggle(block:Block){B(current=>current.includes(block)?current.filter(x=>x!==block):[...current,block])}
 function move(index:number,delta:number){B(current=>{const target=index+delta;if(target<0||target>=current.length)return current;const copy=[...current];[copy[index],copy[target]]=[copy[target],copy[index]];return copy})}
 async function download(format:'csv'|'pdf'){if(!report)return;const current=selection.current;E('');N('');try{const response=await fetch(`/v1/reports/${report.id}/export.${format}?revision=${report.revision}`,{credentials:'same-origin'});if(!response.ok){const body=await response.json().catch(()=>({}));throw new Error(body.message||'Ekspor belum dapat diunduh.')}const blob=await response.blob();if(current!==selection.current)return;const url=URL.createObjectURL(blob);const link=document.createElement('a');link.href=url;link.download=`pantau-report.${format}`;document.body.appendChild(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);N(`Revisi ${report.revision} diunduh sebagai ${format.toUpperCase()}.`)}catch(cause){if(current===selection.current)E(cause instanceof Error?cause.message:'Ekspor belum dapat diunduh.')}}
 async function save(e:FormEvent){e.preventDefault();S(true);E('');N('');try{const body={title,snapshot_id:savedSnapshot,blocks,...(report?{expected_revision:report.revision}:{})};const url=report?`/v1/reports/${report.id}`:`/v1/projects/${projectId}/reports`;const fingerprint=url+JSON.stringify(body);if(pending.current?.fingerprint!==fingerprint)pending.current={fingerprint,key:crypto.randomUUID()};const r=await api<Report>(url,{method:report?'PUT':'POST',headers:{'Idempotency-Key':pending.current.key},body:JSON.stringify(body)});pending.current=null;R(r);N('Laporan tersimpan.');try{H(await api<{revision:number;title:string}[]>(`/v1/reports/${r.id}/revisions`))}catch{H([]);N('Laporan tersimpan; riwayat belum dapat dimuat.')}await load()}catch(e){E(e instanceof ApiError?e.message:'Laporan belum dapat disimpan.')}finally{S(false)}}
 return <section aria-label="Penyusun laporan"><h2>Penyusun laporan</h2><p>Snapshot terikat: {savedSnapshot}</p><label>Laporan tersimpan<select disabled={busy} value={report?.id??''} onChange={e=>{if(e.target.value)void open(e.target.value);else{selection.current++;O(false);R(null);T('');B([]);H([]);SS(snapshotId);E('');N('')}}}><option value="">Laporan baru</option>{list.map(r=><option key={r.id} value={r.id}>{r.title} · v{r.current_revision}</option>)}</select></label>{report&&<p><button type="button" disabled={busy||opening} onClick={()=>void download('csv')}>Unduh CSV revisi {report.revision}</button> <button type="button" disabled={busy||opening} onClick={()=>void download('pdf')}>Unduh PDF revisi {report.revision}</button> Ekspor memakai revisi tersimpan, bukan perubahan yang belum disimpan. PDF maksimal 200 mention; beberapa karakter belum didukung.</p>}
 {report&&<label>Riwayat revisi<select disabled={busy} value={report.revision} onChange={e=>void open(report.id,Number(e.target.value))}>{history.map(h=><option value={h.revision} key={h.revision}>Revisi {h.revision} - {h.title}</option>)}</select></label>}{role==='viewer'&&<p>Anda memiliki akses baca; pengubahan laporan tersedia bagi pemilik dan analis.</p>}<form onSubmit={save}><fieldset disabled={role==='viewer'||busy||opening}><label>Judul<input value={title} onChange={e=>T(e.target.value)} required maxLength={100}/></label><div><span>Preset komposisi:</span><button type="button" onClick={()=>B([])}>Kosong</button><button type="button" onClick={()=>B(types.filter(x=>['overview','trend','sentiment','sources'].includes(x)&&available.includes(x)))}>Analitik tersedia</button></div><fieldset><legend>Blok laporan</legend>{types.map(block=><label key={block}><input type="checkbox" checked={blocks.includes(block)} disabled={!available.includes(block)&&!['mentions','coverage'].includes(block)} onChange={()=>toggle(block)}/>{labels[block]}</label>)}</fieldset><h3>Urutan blok</h3>{blocks.length===0?<p>Belum ada blok. Laporan kosong dapat disimpan.</p>:<ol>{blocks.map((block,i)=><li key={block}>{labels[block]} <button type="button" onClick={()=>move(i,-1)} disabled={i===0}>Naik</button> <button type="button" onClick={()=>move(i,1)} disabled={i===blocks.length-1}>Turun</button></li>)}</ol>}<h3>Pratinjau snapshot terikat</h3>{savedSnapshot!==snapshotId?<p>Buka snapshot yang terikat untuk melihat pratinjau.</p>:blocks.map(block=><article key={block}><h4>{labels[block]}</h4>{block==='coverage'?<p>{coverage.length?coverage.map(x=>x.name).join(', '):'Tidak ada sumber terpilih'}</p>:block==='mentions'?<SnapshotFeed snapshotId={savedSnapshot} bucket={null} timezone={timezone} onAll={()=>{}}/>:available.includes(block)?<AnalyticsBlock snapshotId={savedSnapshot} kind={block} status="ready" coverage={coverage} onBucket={()=>{}}/>:<p>Blok tidak tersedia dalam snapshot aktif.</p>}</article>)}</fieldset><button disabled={role==='viewer'||busy||opening} type="submit">{busy?'Menyimpan...':'Simpan laporan'}</button></form>{error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}</section>
}
