# Pantau

Pantau adalah aplikasi analitik dan pemantauan percakapan berbasis web. Repository ini berisi frontend React, API FastAPI, worker, migrasi PostgreSQL, dan pengujian untuk pengembangan lokal.

> **Status:** proyek masih dalam pengembangan. Sebagian data dan dashboard dapat menggunakan data contoh; koneksi platform, kualitas analisis, keamanan, dan operasional produksi perlu divalidasi sebelum digunakan untuk layanan publik. Jangan menganggap data contoh sebagai data live.

## Kemampuan

- Pengelolaan akun, proyek, brand, sumber data, dan akses.
- Impor serta pengolahan dataset, analisis sentimen dan mention, dashboard, serta visualisasi termasuk peta.
- Alur analitik dan AI dengan konfigurasi penyedia dan sumber data yang sesuai.
- Konektor dan penjadwalan dengan kemampuan yang bergantung pada konfigurasi, izin dan ketersediaan penyedia. Ketersediaan akses langsung untuk setiap platform sosial belum dijamin.

## Teknologi dan struktur

- **Frontend:** React, TypeScript, Vite, Tailwind CSS, ECharts, Recharts, dan Leaflet.
- **Backend:** Python, FastAPI, SQLAlchemy, Alembic, PostgreSQL, dan worker terpisah.

```text
product/
  backend/      API, migrasi dan pengujian
  frontend/     aplikasi web dan pengujian browser
  scripts/      utilitas pengembangan lokal
  deployment/   konfigurasi contoh deployment
  templates/    template data
  .env.example  contoh nama konfigurasi tanpa rahasia
```

## Menjalankan di Windows

Siapkan Python 3.12, [uv](https://docs.astral.sh/uv/), Node.js yang kompatibel dengan Vite, dan PostgreSQL 18. Helper di bawah membuat cluster khusus pada `127.0.0.1:55432`; default binary PostgreSQL adalah `C:\Program Files\PostgreSQL\18\bin`. Gunakan opsi `--pg-bin` jika lokasi berbeda. Jangan membuat `product/.env` secara manual sebelum inisialisasi; helper membuat konfigurasi dan rahasia lokalnya sendiri.

Dari direktori repository, buka PowerShell:

```powershell
cd product/backend
uv sync --frozen --python 3.12
.\.venv\Scripts\python.exe ..\scripts\local_database.py start
uv run alembic upgrade head
uv run python ..\scripts\configure_worker.py
```

Untuk membuat akun awal, isi alamat email sendiri dan jalankan bootstrap. Masukkan dua password kuat yang berbeda melalui prompt tersembunyi. Bootstrap tidak mereset password akun yang sudah ada.

```powershell
$env:PANTAU_BOOTSTRAP_ADMIN_EMAIL = 'admin@example.com'
$env:PANTAU_BOOTSTRAP_USER_EMAIL = 'user@example.com'
uv run python -m pantau.bootstrap_v2
```

Akun awal bernama `alfin-admin` dan `alfin-user`. Penggantian password awal diwajibkan. Data contoh opsional dapat dibuat dengan `uv run python -m pantau.seed_v2`; jangan menjalankan seed pada database produksi.

Jalankan proses berikut pada terminal terpisah:

```powershell
# API, dari product/backend
uv run uvicorn pantau.main:create_app --factory --host 127.0.0.1 --port 8000 --no-access-log
```

```powershell
# Worker, dari product/backend
uv run python -m pantau.worker
```

```powershell
# Frontend, dari product/frontend
npm ci
npm run dev
```

Buka <http://127.0.0.1:5173/>. Dokumentasi API lokal tersedia di <http://127.0.0.1:8000/docs>. Hentikan proses dengan Ctrl+C. Untuk menghentikan cluster lokal Pantau, jalankan `.\.venv\Scripts\python.exe ..\scripts\local_database.py stop` dari direktori backend.

## Pengujian

```powershell
# product/backend; PostgreSQL test lokal harus berjalan
uv run ruff check src tests migrations
uv run pytest -q

# product/frontend
npm ci
npm run build
```

Tes backend dan browser tertentu menggunakan database `pantau_test` dan dapat mengubah isinya. Gunakan database pengujian terisolasi, jangan database produksi, dan jangan jalankan suite yang berbagi database test secara bersamaan. Konfigurasi Playwright tersedia di direktori frontend.

## Konfigurasi dan keamanan

`.env.example` hanya contoh. Jangan commit `.env`, credential, data pengguna, database lokal, token, kunci, model, hasil tes, ataupun backup. File tersebut dikecualikan melalui `.gitignore`; simpan secret pada lingkungan yang aman. Kredensial atau integrasi eksternal harus dikonfigurasi sendiri sesuai izin penyedia.

Konfigurasi di `product/deployment/` adalah bahan awal, bukan jaminan siap produksi. Sebelum penerapan publik, lakukan audit keamanan, konfigurasi domain dan HTTPS, email, backup dan pemulihan, monitoring, privasi/retensi, serta uji end-to-end dengan data dan konektor yang diizinkan.

