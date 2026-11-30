import {useEffect,useMemo,useRef,useState} from 'react'
import * as L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import './geographic_sentiment.css'

type Mention={city:string;sentiment:'Positif'|'Negatif'|'Netral'}
type GeoFeature={properties:{name:string};geometry:unknown}
type GeoData={type:'FeatureCollection';features:GeoFeature[]}
const locations:Record<string,string>={Jakarta:'Daerah Khusus Ibukota Jakarta',Bandung:'Jawa Barat',Surabaya:'Jawa Timur',Medan:'Sumatera Utara',Makassar:'Sulawesi Selatan',Denpasar:'Bali'}
const province=(name:string)=>name.toLocaleLowerCase('id').replace(/\s+/g,' ').trim()
type Totals={name:string;total:number;positive:number;negative:number;neutral:number;score:number}
export function GeographicSentiment({rows}:{rows:Mention[]}){
 const [mapData,setMapData]=useState<GeoData|null>(null),[error,setError]=useState(''),[tileError,setTileError]=useState(false),[selected,setSelected]=useState<string|null>(null)
 const container=useRef<HTMLDivElement>(null), mapRef=useRef<L.Map|null>(null), group=useRef<L.GeoJSON|null>(null)
 useEffect(()=>{const controller=new AbortController();fetch(`${import.meta.env.BASE_URL}indonesia-provinces.geojson`,{signal:controller.signal}).then(async res=>{if(!res.ok)throw new Error('Peta provinsi tidak dapat dimuat.');const data=await res.json() as GeoData;if(data.type!=='FeatureCollection'||!Array.isArray(data.features)||!data.features.length)throw new Error('Format peta tidak valid.');setMapData(data)}).catch((err:unknown)=>{if(!controller.signal.aborted)setError(err instanceof Error?err.message:'Peta tidak dapat dimuat.')});return()=>controller.abort()},[])
 const values=useMemo(()=>{const groups=new Map<string,Totals>();for(const row of rows){const name=locations[row.city];if(!name)continue;const v=groups.get(name)??{name,total:0,positive:0,negative:0,neutral:0,score:0};v.total++;if(row.sentiment==='Positif')v.positive++;else if(row.sentiment==='Negatif')v.negative++;else v.neutral++;groups.set(name,v)}return [...groups.values()].map(x=>({...x,score:Math.round((x.positive-x.negative)/x.total*1000)/10})).sort((a,b)=>b.total-a.total)},[rows])
 const mapped=useMemo(()=>values.map(v=>({...v,geoName:mapData?.features.find(f=>province(f.properties.name)===province(v.name))?.properties.name})),[values,mapData])
 const unmatched=mapped.filter(v=>!v.geoName),active=selected?mapped.find(v=>v.geoName===selected):undefined
 useEffect(()=>{
  if(!container.current||!mapData)return
  const map=L.map(container.current,{scrollWheelZoom:false,attributionControl:true}).fitBounds([[-11,95],[6,141]],{padding:[12,12]})
  mapRef.current=map
  const tileUrl=import.meta.env.VITE_OSM_TILE_URL || 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
  const tiles=L.tileLayer(tileUrl,{maxZoom:19,attribution:'&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'}).addTo(map)
  tiles.on('tileerror',()=>setTileError(true))
  const observer=new ResizeObserver(()=>map.invalidateSize());observer.observe(container.current)
  return()=>{observer.disconnect();map.remove();mapRef.current=null;group.current=null}
 },[mapData])
 useEffect(()=>{
  const map=mapRef.current;if(!map||!mapData)return
  if(group.current)group.current.remove()
  const layer=L.geoJSON(mapData as GeoJSON.GeoJsonObject,{
   style:feature=>{const name=feature?.properties?.name as string|undefined;const row=mapped.find(x=>x.geoName===name);return {color:name===selected?'#133d30':'#fff',weight:name===selected?2:0.8,fillColor:!row?'#cfdad4':row.score>0?'#10b981':row.score<0?'#ef4444':'#f59e0b',fillOpacity:row?0.65:0.28}},
   onEachFeature:(feature,featureLayer)=>{const name=String(feature.properties?.name??'');const row=mapped.find(x=>x.geoName===name);const info=document.createElement('div');info.textContent=row?`${name} · ${row.total} mention · skor ${row.score}`:`${name} · tidak ada sampel dummy`;featureLayer.bindTooltip(info,{sticky:true});featureLayer.on('click',()=>setSelected(name))}
  }).addTo(map)
  group.current=layer
  return()=>{layer.remove();if(group.current===layer)group.current=null}
 },[mapData,mapped,selected])
 return <section className="geo-card" aria-label="Sebaran sentimen geografis"><div className="geo-header"><div><span className="geo-eyebrow">GEOGRAPHIC SENTIMENT DISTRIBUTION</span><h3>Sebaran sentimen di Indonesia</h3><p>Net sentiment score per provinsi dari lokasi dummy, mengikuti filter di atas.</p></div><span className="geo-badge">DATA DUMMY</span></div><div className="geo-kpis"><div><span>Provinsi bersampel</span><strong>{mapped.filter(x=>x.geoName).length}</strong></div><div><span>Mention dengan lokasi</span><strong>{values.reduce((sum,x)=>sum+x.total,0)}</strong></div><div><span>Provinsi terpilih</span><strong>{selected??'Semua wilayah'}</strong></div></div>{error?<p role="alert" className="geo-state">{error}</p>:!mapData?<p role="status" className="geo-state">Memuat peta Indonesia...</p>:<><p className="geo-help">Klik provinsi untuk detail; gunakan tombol +/− atau cubit untuk zoom. Abu-abu berarti tidak ada sampel.</p>{tileError&&<p role="status" className="geo-state">Sebagian peta dasar OpenStreetMap tidak dapat dimuat. Periksa koneksi internet; batas dan data dummy tetap tersedia.</p>}<div ref={container} className="geo-leaflet" role="region" aria-label="Peta OpenStreetMap sentimen provinsi"/><div className="geo-map-legend"><div className="geo-swatches"><span><i style={{background:'#10b981'}}/> Positif (&gt; 0)</span><span><i style={{background:'#ef4444'}}/> Negatif (&lt; 0)</span><span><i style={{background:'#f59e0b'}}/> Seimbang (0)</span><span><i/> Tidak ada sampel dummy</span></div><button className="secondary-button" onClick={()=>setSelected(null)}>Tampilkan semua wilayah</button></div>{unmatched.length>0&&<p role="alert">Nama wilayah tidak cocok dengan peta: {unmatched.map(v=>v.name).join(', ')}.</p>}<div className="geo-detail" aria-live="polite"><h4>{selected?`Detail ${selected}`:'Ringkasan per provinsi'}</h4>{selected&&!active?<p>Wilayah ini belum memiliki sampel dummy pada filter saat ini.</p>:<div className="geo-table-wrap"><table><thead><tr><th>Provinsi</th><th>Mention</th><th>Positif</th><th>Negatif</th><th>Netral</th><th>Skor</th></tr></thead><tbody>{(active?[active]:mapped).map(v=><tr key={v.name}><th scope="row"><button type="button" onClick={()=>setSelected(v.geoName??null)}>{v.name}</button></th><td>{v.total}</td><td>{v.positive}</td><td>{v.negative}</td><td>{v.neutral}</td><td>{v.score}</td></tr>)}</tbody></table>{!mapped.length&&<p>Tidak ada sampel lokasi untuk filter ini.</p>}</div>}</div></>}<p className="geo-foot">Skor = (positif − negatif) ÷ seluruh mention terklasifikasi × 100. Lokasi dan sentimen adalah contoh, bukan hasil pengamatan nyata. Batas wilayah telah disederhanakan untuk visualisasi dan bukan acuan resmi.</p><p className="geo-foot">Batas: <a href="https://github.com/AlfianAliM/Indonesia-GeoJSON" target="_blank" rel="noreferrer noopener">Indonesia-GeoJSON</a> · lisensi MIT menurut repositori. <a href="https://www.openstreetmap.org/fixthemap" target="_blank" rel="noreferrer noopener">Laporkan masalah peta</a>.</p></section>
}
