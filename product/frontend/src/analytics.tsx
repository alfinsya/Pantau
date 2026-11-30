import { useEffect, useState } from 'react'
import { Bar, BarChart, CartesianGrid, Cell, ComposedChart, Legend, Line, Pie, PieChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { api } from './api'

type Overview = {kind:'overview';total:number;positive:number;negative:number;neutral:number;unknown:number}
type Trend = {kind:'trend';timezone:string;buckets:{date:string;total:number;positive:number;negative:number;neutral:number;unknown:number}[]}
type Sentiment = {kind:'sentiment';positive:number;negative:number;neutral:number;unknown:number;opinionated:number;positive_share:number|null;negative_share:number|null}
type Sources = {kind:'sources';sources:{source_id:string;count:number}[]}
type Data = Overview | Trend | Sentiment | Sources
type Envelope = {status:string; data:Data|null}
const count = (v:unknown):v is number => Number.isSafeInteger(v) && (v as number)>=0
function validData(d:Data):boolean {
 if(!d || typeof d !== 'object') return false
 const counts=(v:{positive:number;negative:number;neutral:number;unknown:number})=>count(v.positive)&&count(v.negative)&&count(v.neutral)&&count(v.unknown)
 if(d.kind==='overview')return counts(d)&&count(d.total)&&d.total===d.positive+d.negative+d.neutral+d.unknown
 if(d.kind==='sentiment')return counts(d)&&count(d.opinionated)&&d.opinionated===d.positive+d.negative&&(d.opinionated===0?d.positive_share===null&&d.negative_share===null:typeof d.positive_share==='number'&&typeof d.negative_share==='number'&&Math.abs(d.positive_share-d.positive/d.opinionated)<1e-9&&Math.abs(d.negative_share-d.negative/d.opinionated)<1e-9)
 if(d.kind==='sources')return Array.isArray(d.sources)&&d.sources.every(x=>x!==null&&typeof x==='object'&&typeof x.source_id==='string'&&count(x.count))
 if(d.kind==='trend')return typeof d.timezone==='string'&&Array.isArray(d.buckets)&&d.buckets.every(b=>b!==null&&typeof b==='object'&&typeof b.date==='string'&&/^\d{4}-\d{2}-\d{2}$/.test(b.date)&&counts(b)&&count(b.total)&&b.total===b.positive+b.negative+b.neutral+b.unknown)
 return false
}
export function AnalyticsBlock({snapshotId,kind,status,coverage,onBucket}:{snapshotId:string;kind:string;status:string;coverage:{id:string;name:string}[];onBucket:(date:string)=>void}) {
 const [block,setBlock]=useState<Envelope|null>(null), [error,setError]=useState(false)
 useEffect(()=>{let active=true;setBlock(null);setError(false);if(status!=='ready')return ()=>{active=false};api<Envelope>(`/v1/snapshots/${snapshotId}/blocks/${kind}`).then(x=>{if(active)setBlock(x)}).catch(()=>{if(active)setError(true)});return()=>{active=false}},[snapshotId,kind,status])
 if(status==='empty')return <p>Tidak ada mention pada filter ini.</p>
 if(status!=='ready')return null
 if(error)return <p role="alert">Hasil blok belum dapat dimuat.</p>
 if(!block)return <p role="status">Memuat hasil blok…</p>
 if(block.status!=='ready'||!block.data||block.data.kind!==kind||!validData(block.data))return <p role="alert">Format hasil blok tidak sesuai.</p>
 const data=block.data
 if(data.kind==='overview')return <div className="analytics-metrics">{[['Total mention',data.total],['Positif',data.positive],['Negatif',data.negative],['Netral',data.neutral],['Belum diketahui',data.unknown]].map(([label,value])=><div key={label}><span>{label}</span><strong>{value}</strong></div>)}<p>Reach belum tersedia.</p></div>
 if(data.kind==='sentiment') { const parts=[{name:'Positif',value:data.positive,color:'#267b68'},{name:'Negatif',value:data.negative,color:'#bf554e'},{name:'Netral',value:data.neutral,color:'#7b8990'},{name:'Belum diketahui',value:data.unknown,color:'#ba8b39'}]; return <div><p>Distribusi sentimen - jumlah mention</p><div className="analytics-chart"><ResponsiveContainer width="100%" height={230}><PieChart><Pie data={parts} dataKey="value" nameKey="name" isAnimationActive={false}>{parts.map(x=><Cell key={x.name} fill={x.color}/>)}</Pie><Tooltip/></PieChart></ResponsiveContainer></div><table><caption>Jumlah per sentimen</caption><tbody>{parts.map(x=><tr key={x.name}><th scope="row">{x.name}</th><td>{x.value}</td></tr>)}</tbody></table><p>Sentimen beropini: {data.opinionated} mention (positif + negatif).</p><p>Positif: {data.positive_share===null?'tidak tersedia':`${(100*data.positive_share).toFixed(1)}%`} | Negatif: {data.negative_share===null?'tidak tersedia':`${(100*data.negative_share).toFixed(1)}%`}</p></div> }
 if(data.kind==='sources')return <ul>{data.sources.map(x=><li key={x.source_id}>{coverage.find(s=>s.id===x.source_id)?.name??x.source_id}: {x.count}</li>)}</ul>
 return <div><p>Jumlah mention per hari · {data.timezone}</p><div className="analytics-chart"><ResponsiveContainer width="100%" height={230}><ComposedChart data={data.buckets}><CartesianGrid strokeDasharray="3 3"/><XAxis dataKey="date"/><YAxis allowDecimals={false}/><Tooltip/><Bar isAnimationActive={false} dataKey="total" name="Mention" fill="#267b68" fillOpacity={0.25} onClick={(entry)=>{if(typeof entry.payload?.date==='string')onBucket(entry.payload.date)}}/><Line isAnimationActive={false} type="linear" dataKey="total" name="Tren" stroke="#195e4e" strokeWidth={2} dot={{r:3}} legendType="none"/></ComposedChart></ResponsiveContainer></div><p>Sentimen per hari - jumlah mention</p><div className="analytics-chart"><ResponsiveContainer width="100%" height={230}><BarChart data={data.buckets}><CartesianGrid strokeDasharray="3 3"/><XAxis dataKey="date"/><YAxis allowDecimals={false}/><Tooltip/><Legend/><Bar isAnimationActive={false} dataKey="positive" name="Positif" fill="#267b68"/><Bar isAnimationActive={false} dataKey="negative" name="Negatif" fill="#bf554e"/><Bar isAnimationActive={false} dataKey="neutral" name="Netral" fill="#7b8990"/><Bar isAnimationActive={false} dataKey="unknown" name="Belum diketahui" fill="#ba8b39"/></BarChart></ResponsiveContainer></div><details><summary>Tabel data tren</summary><table><thead><tr><th>Tanggal</th><th>Mention</th><th>Positif</th><th>Negatif</th><th>Netral</th><th>Belum diketahui</th></tr></thead><tbody>{data.buckets.map(b=><tr key={b.date}><td><button type="button" onClick={()=>onBucket(b.date)} aria-label={`Lihat mention ${b.date}`}>{b.date}</button></td><td>{b.total}</td><td>{b.positive}</td><td>{b.negative}</td><td>{b.neutral}</td><td>{b.unknown}</td></tr>)}</tbody></table></details></div>
}
