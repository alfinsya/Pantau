import { useEffect } from 'react'
import { ArrowRight, Database, FileSearch, Layers, Radar, ShieldCheck } from 'lucide-react'
import { Link, useLocation } from 'react-router-dom'

const sections = [
  { id: 'fitur', title: 'Fitur', icon: FileSearch, body: 'Kelola proyek dan brand, impor CSV, lalu tinjau sentimen serta asal setiap mention.' },
  { id: 'solusi', title: 'Untuk berbagai kebutuhan', icon: Layers, body: 'Pisahkan pekerjaan berdasarkan ruang kerja dan proyek untuk meninjau percakapan yang Anda miliki haknya.' },
  { id: 'produk', title: 'Gambaran produk', icon: Database, body: 'Setiap impor memiliki riwayat, dan snapshot menyimpan referensi revisi agar hasil dapat ditelusuri.' },
  { id: 'harga', title: 'Harga', icon: ShieldCheck, body: 'Informasi harga belum ditetapkan. Pantau saat ini tersedia untuk pengembangan lokal.' },
  { id: 'tentang', title: 'Tentang Pantau', icon: Radar, body: 'Pantau adalah aplikasi analitik lokal yang dirancang untuk membantu memahami percakapan dari data yang jelas asalnya.' },
  { id: 'kontak', title: 'Kontak', icon: ArrowRight, body: 'Informasi kontak belum tersedia.' },
]
export function Landing() {
  const location = useLocation()
  useEffect(() => { window.scrollTo(0, 0) }, [location.pathname])
  useEffect(() => {
    document.title = 'Pantau — pahami percakapan dari data Anda'
    const entries: [string, string, string][] = [
      ['name', 'description', 'Pantau membantu meninjau mention, sentimen, dan laporan dari data CSV yang dapat ditelusuri.'],
      ['property', 'og:title', 'Pantau — pahami percakapan dari data Anda'],
      ['property', 'og:description', 'Analitik dan laporan dari data Anda, dengan sumber dan revisi yang jelas.'],
      ['property', 'og:type', 'website'],
    ]
    const cleanups = entries.map(([attribute, key, content]) => {
      let node = document.head.querySelector<HTMLMetaElement>(`meta[${attribute}="${key}"]`)
      const existing = node?.content
      if (!node) { node = document.createElement('meta'); node.setAttribute(attribute, key); document.head.appendChild(node) }
      node.content = content
      return () => { if (existing === undefined) node?.remove(); else if (node) node.content = existing }
    })
    return () => { cleanups.forEach(cleanup => cleanup()) }
  }, [])
  return <div className="landing"><a className="skip-link" href="#konten">Lewati ke konten</a>
    <header className="landing-header"><Link className="landing-brand" to="/home"><Radar size={25}/> pantau<span>.</span></Link><nav aria-label="Navigasi situs"><Link to="/fitur">Fitur</Link><Link to="/solusi">Solusi</Link><Link to="/tentang">Tentang</Link><Link to="/harga">Harga</Link><Link to="/kontak">Kontak</Link></nav><details className="landing-mobile-menu"><summary>Menu</summary><nav aria-label="Navigasi situs mobile"><Link to="/fitur">Fitur</Link><Link to="/solusi">Solusi</Link><Link to="/tentang">Tentang</Link><Link to="/harga">Harga</Link><Link to="/kontak">Kontak</Link></nav></details><Link className="landing-cta" to="/login">Masuk ke Pantau <ArrowRight size={16}/></Link></header>
    <main id="konten"><section className="landing-hero"><div><span className="landing-kicker">KEJELASAN DIMULAI DARI SUMBER</span><h1>Setiap percakapan punya <em>konteks.</em></h1><p>Pantau menghubungkan dataset berversi, analisis database, dan pekerjaan analitik yang dapat ditelusuri.</p><Link className="landing-cta" to="/login">Masuk ke Pantau <ArrowRight size={17}/></Link><p className="landing-small">Mode pengembangan lokal · Data diimpor dari CSV</p></div>
      <div className="landing-preview" role="region" aria-label="Ilustrasi alur kerja Pantau"><span>ILUSTRASI ALUR KERJA</span><div className="landing-preview-row"><Database/><div><strong>Data Anda</strong><p>Impor CSV yang berizin</p></div></div><div className="landing-preview-row"><ShieldCheck/><div><strong>Riwayat yang jelas</strong><p>Sumber, versi, dan sentimen</p></div></div><div className="landing-preview-row"><Layers/><div><strong>Snapshot terikat revisi</strong><p>Analisis dan laporan dari data yang sama</p></div></div></div></section>
      <section className="landing-content"><div className="landing-intro"><span className="landing-kicker">DIBANGUN UNTUK KONTEKS</span><h2>Dari data menuju pemahaman.</h2><p>Mulai dengan sumber yang Anda percaya, lalu pahami apa yang tersedia dan apa yang masih memerlukan perhatian.</p></div><div className="landing-grid">{sections.map(s=><article id={s.id} key={s.id}><s.icon size={22}/><h3>{s.title}</h3><p>{s.body}</p></article>)}</div></section>
      <section className="landing-content landing-process"><span className="landing-kicker">CARA KERJA</span><h2>Jelas dari awal hingga laporan.</h2><div className="landing-grid"><article><h3>1. Siapkan data</h3><p>Buat proyek dan impor CSV yang Anda berhak gunakan. Tinjau hasil validasi sebelum melanjutkan.</p></article><article><h3>2. Tinjau dan analisis</h3><p>Periksa mention dan sentimen, lalu buat snapshot dengan periode serta sumber yang Anda pilih.</p></article><article><h3>3. Susun laporan</h3><p>Pilih blok dari snapshot yang sama, atur urutannya, dan simpan revisi untuk dibuka kembali.</p></article></div></section>
      <section className="landing-content landing-faq" aria-label="Pertanyaan umum"><span className="landing-kicker">PERTANYAAN UMUM</span><h2>Hal yang perlu diketahui.</h2><details><summary>Apakah Pantau memantau media sosial secara langsung?</summary><p>Belum. Versi lokal memakai data CSV yang Anda impor; konektor langsung memerlukan penyedia dan izin yang sesuai.</p></details><details><summary>Bagaimana sentimen ditentukan?</summary><p>Label berasal dari data impor atau koreksi manual. Klasifikasi otomatis belum aktif.</p></details><details><summary>Apakah laporan menggunakan data contoh?</summary><p>Tidak. Laporan menggunakan snapshot dari data yang Anda sediakan. Gambar pada halaman ini adalah ilustrasi alur kerja.</p></details><Link className="landing-cta" to="/login">Masuk ke Pantau <ArrowRight size={17}/></Link></section></main>
    <footer className="landing-footer"><strong>pantau.</strong><span>Pengembangan lokal · Belum untuk produksi</span><nav aria-label="Navigasi footer"><Link to="/tentang">Tentang</Link><Link to="/kontak">Kontak</Link><Link to="/login">Aplikasi</Link></nav></footer>
  </div>
}
