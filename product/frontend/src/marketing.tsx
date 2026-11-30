import {useEffect} from 'react'
import {Link, useLocation} from 'react-router-dom'
import {ArrowRight, Radar} from 'lucide-react'

type Page = {title:string; kicker:string; description:string; sections:{title:string; text:string; status?:string}[]}
const pages:Record<string,Page>={
 '/fitur':{title:'Fitur yang menjaga konteks',kicker:'FITUR PANTAU',description:'Dari CSV yang Anda miliki hingga laporan yang dapat ditelusuri.',sections:[
  {title:'Brand monitoring dari data Anda',text:'Kelola proyek, brand, dan aturan pencocokan untuk meninjau mention dari sumber yang Anda impor.',status:'Tersedia lokal'},
  {title:'Impor CSV dan provenance',text:'Validasi file, tinjau hasil, lalu telusuri sumber dan revisi dataset.',status:'Tersedia lokal'},
  {title:'Dashboard analitik',text:'Gunakan snapshot untuk membaca tren, distribusi sentimen dan cakupan sumber dalam periode yang dipilih.',status:'Tersedia lokal'},
  {title:'Tinjauan sentimen',text:'Gunakan label dari impor atau koreksi manual; label yang tidak diketahui tetap ditandai unknown.',status:'Tersedia lokal'},
  {title:'Eksplorasi mention',text:'Buka mention dan provenance yang dipin ke snapshot, termasuk drill-down dari tanggal pada grafik.',status:'Tersedia lokal'},
  {title:'Penyusun laporan',text:'Susun blok, lihat pratinjau dan simpan revisi laporan yang terikat pada satu snapshot.',status:'Tersedia lokal'},
  {title:'Perbandingan kompetitor dan AI',text:'Perbandingan multi-brand, konektor live, dan insight AI belum aktif.',status:'Belum tersedia'}]},
 '/solusi':{title:'Konteks untuk berbagai tim',kicker:'SOLUSI',description:'Gunakan data yang berhak Anda proses untuk menjawab pertanyaan yang berbeda.',sections:[
  {title:'Manajemen brand',text:'Tinjau percakapan terkait brand berdasarkan data dan periode yang dipilih.'},
  {title:'Tim pemasaran',text:'Amati perubahan volume mention dan sentimen dalam dataset yang tersedia.'},
  {title:'Pengalaman pelanggan',text:'Telusuri mention dan sumbernya untuk memahami konteks umpan balik.'},
  {title:'Riset dan analitik',text:'Simpan snapshot dan laporan agar analisis dapat ditinjau kembali.'},
  {title:'Hubungan masyarakat',text:'Pelajari percakapan yang dikumpulkan secara sah dan bagikan temuan melalui laporan internal.'}]},
 '/tentang':{title:'Tentang Pantau',kicker:'TENTANG PRODUK',description:'Pantau membantu memahami percakapan dari data dengan asal yang jelas.',sections:[
  {title:'Dibangun untuk keterlacakan',text:'Sumber, versi data, penilaian, dan snapshot memberi konteks pada hasil analitik.'},
  {title:'Status pengembangan',text:'Pantau saat ini adalah aplikasi pengembangan lokal dan belum dinyatakan siap produksi.'}]},
 '/harga':{title:'Informasi harga',kicker:'HARGA',description:'Paket komersial belum tersedia.',sections:[{title:'Status saat ini',text:'Pantau tersedia sebagai aplikasi pengembangan lokal. Harga dan paket belum ditetapkan; tidak ada checkout atau langganan aktif.'}]},
 '/kontak':{title:'Kontak',kicker:'KONTAK',description:'Informasi kontak bisnis belum tersedia.',sections:[{title:'Status kontak',text:'Kanal kontak resmi belum ditetapkan. Halaman ini tidak mengirim pesan atau membuat permintaan.'}]},
}
const nav=[['/home','Beranda'],['/fitur','Fitur'],['/solusi','Solusi'],['/tentang','Tentang'],['/harga','Harga'],['/kontak','Kontak']]
export function MarketingPage(){
 const {pathname}=useLocation();const page=pages[pathname]
 useEffect(()=>{const previousTitle=document.title;document.title=`${page.title} | Pantau`;const items:[string,string,string][]=[['name','description',page.description],['property','og:title',`${page.title} | Pantau`],['property','og:description',page.description],['property','og:type','website']];const restore=items.map(([attr,key,value])=>{let node=document.head.querySelector<HTMLMetaElement>(`meta[${attr}="${key}"]`);const previous=node?.content;if(!node){node=document.createElement('meta');node.setAttribute(attr,key);document.head.appendChild(node)}node.content=value;return()=>{if(previous===undefined)node?.remove();else if(node)node.content=previous}});return()=>{document.title=previousTitle;restore.forEach(f=>f())}},[page])
 return <div className="landing"><a className="skip-link" href="#konten">Lewati ke konten</a><header className="landing-header"><Link className="landing-brand" to="/home"><Radar size={25}/> pantau<span>.</span></Link><nav aria-label="Navigasi situs">{nav.map(([href,label])=><Link key={href} to={href} aria-current={href===pathname?'page':undefined}>{label}</Link>)}</nav><details className="landing-mobile-menu"><summary>Menu</summary><nav aria-label="Navigasi situs mobile">{nav.map(([href,label])=><Link key={href} to={href}>{label}</Link>)}</nav></details><Link className="landing-cta" to="/">Buka aplikasi <ArrowRight size={16}/></Link></header><main id="konten"><section className="marketing-page"><span className="landing-kicker">{page.kicker}</span><h1>{page.title}</h1><p className="marketing-lead">{page.description}</p><div className="landing-grid">{page.sections.map(s=><article key={s.title}><h2>{s.title}</h2>{s.status&&<strong className="marketing-status">{s.status}</strong>}<p>{s.text}</p></article>)}</div><Link className="landing-cta" to="/">Buka ruang kerja <ArrowRight size={16}/></Link></section></main><footer className="landing-footer"><strong>pantau.</strong><span>Pengembangan lokal - Belum untuk produksi</span><nav aria-label="Navigasi footer">{nav.map(([href,label])=><Link key={href} to={href}>{label}</Link>)}</nav></footer></div>
}
