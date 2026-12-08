# Token Monitor (Solana)

Report HTML yang memantau hingga 10 token Solana. Data diambil otomatis **setiap 10 menit oleh GitHub Actions** (tanpa PC menyala), lalu report diterbitkan ke **GitHub Pages** sehingga bisa dibuka dari HP atau laptop mana pun.

Isi report:

- **Overview**: semua token dalam satu tabel (harga, MC, likuiditas, volume, buy/sell, net flow, holder, konsentrasi top 20, sinyal) + gabungan alert + grafik perbandingan harga.
- **Tab per token**:
  - Pilihan periode **1 jam, 6 jam, 12 jam, 24 jam, 3 hari, 7 hari, custom N jam, atau tanggal dari–sampai**. Semua angka dihitung ulang langsung di browser.
  - KPI: harga, MC, likuiditas (dan perubahannya), volume & jumlah buy/sell (DexScreener), net flow, pembeli/penjual unik, holder, top 10/top 20.
  - **Sinyal** akumulasi/distribusi (net flow 50%, pembeli vs penjual unik 20%, arah transaksi menengah+whale 30%, plus sedikit bobot perubahan holder).
  - **Grafik kepemilikan top 20 dari jam ke jam**: per holder (garis), stacked, atau total top 10/top 20.
  - **Tabel top 20 holder**: % supply, perubahan di periode, status (Akumulasi / Distribusi / Tetap / Baru), buy & sell (berapa kali, total), avg buy (dan MC setara), avg sell, realized, unrealized, total PnL.
  - Top pembeli & penjual bersih (label Baru / Tambah posisi / Jual sebagian / Keluar total), ukuran transaksi retail/menengah/whale.
  - **Dev, sniper (beli ≤ 30 detik setelah launch), bundler (beli di blok yang sama)**: saldo awal & akhir periode.
  - **Cluster wallet** (sumber dana sama, didanai holder lain, saling transfer, terima dari pengirim sama, dibelikan wallet lain) dengan % supply gabungan dan statusnya.
  - **Fresh wallet** (umur < 24 jam saat beli) beserta sumber dananya.
  - **Alert otomatis**: dev/sniper/bundler jual, top holder jual ≥ 20% posisinya, holder baru ≥ 1% masuk top 20, holder keluar total, likuiditas turun ≥ 20%, harga turun ≥ 30% atau naik ≥ 50%, konsentrasi top 20 berubah ≥ 3 pp, cluster bergerak ≥ 0,5% supply, transaksi whale, banyak fresh wallet.
  - Klik wallet mana pun untuk melihat grafik saldonya dari jam ke jam dan semua transaksinya (link Solscan).

---

## Setup (sekali saja, sekitar 10 menit)

### 1. API key Helius (gratis)
1. Daftar di https://dashboard.helius.dev (bisa pakai Google).
2. Buka menu **API Keys**, salin key-nya.

### 2. Jadikan repo publik
GitHub Pages gratis hanya untuk repo publik (repo privat butuh GitHub Pro).

**Settings → General →** paling bawah **Danger Zone → Change visibility → Make public**.

> Yang ikut terlihat publik hanya data on-chain (memang publik) dan kode. **API key Helius tetap rahasia** karena disimpan sebagai *secret*, tidak pernah masuk ke file.
> Link report juga bisa dibuka siapa pun yang tahu alamatnya.

### 3. Simpan API key sebagai secret
**Settings → Secrets and variables → Actions → New repository secret**
- Name: `HELIUS_API_KEY`
- Secret: tempel key dari Helius → **Add secret**

### 4. Aktifkan GitHub Pages
**Settings → Pages → Build and deployment → Source: GitHub Actions**

### 5. Isi daftar token
Buka file **`config.yml`** di GitHub, klik ikon pensil (Edit), tambahkan alamat token (maks. 10), lalu **Commit changes**.

```yaml
tokens:
  - mint: DfkdLPWfGUbCmdPPPtir7ZzyW1pEfTPFbBdecL5hpump
    label: DUNESDAY
  - mint: ALAMAT_TOKEN_LAIN
```

Setiap kali `config.yml` diubah, workflow langsung jalan sendiri. Bisa juga dijalankan manual: tab **Actions → Token Monitor → Run workflow**.

### 6. Buka report
`https://<username>.github.io/<nama-repo>/`  (link juga muncul di **Settings → Pages** dan di hasil workflow).

Halaman me-refresh data sendiri tiap 5 menit kalau dibiarkan terbuka.

---

## Supaya jadwal 10 menit tidak bolong (disarankan)

Jadwal bawaan GitHub (`schedule`) sering terlambat atau dilewati, bahkan bisa berjam-jam. Pemicu dari luar jauh lebih tepat waktu:

1. **Buat token GitHub khusus** di https://github.com/settings/personal-access-tokens/new
   - Token name: `token-monitor-trigger`, Expiration: 1 tahun (atau sesuai keinginan)
   - Repository access: **Only select repositories** → `token-monitor`
   - Permissions → Repository permissions → **Actions: Read and write**
   - Generate token, lalu salin (hanya tampil sekali). Jangan dibagikan ke siapa pun.
2. **Daftar gratis di https://cron-job.org**, lalu **Create cronjob**:
   - URL: `https://api.github.com/repos/<username>/token-monitor/actions/workflows/monitor.yml/dispatches`
   - Execution schedule: **Every 10 minutes**
   - Tab **Advanced**: Request method **POST**; Headers:
     - `Authorization` = `Bearer <token dari langkah 1>`
     - `Accept` = `application/vnd.github+json`
     - `X-GitHub-Api-Version` = `2022-11-28`
   - Request body: `{"ref":"main"}`
   - Save. Respons sukses dari GitHub adalah **204**.

Jadwal bawaan GitHub tetap aktif sebagai cadangan. Kalau dua pemicu datang bersamaan, GitHub hanya menjalankan satu (yang lain menunggu/dibatalkan), jadi kredit Helius tidak dobel.

## Cara kerja

```
GitHub Actions (tiap 10 menit)
  ├─ DexScreener   → harga, MC, likuiditas, volume & jumlah buy/sell 1 jam (gratis)
  ├─ Helius RPC    → top 20 holder, saldo wallet yang dilacak, transaksi baru, umur & sumber dana wallet
  ├─ data/         → disimpan di repo (JSONL per hari/bulan) lalu di-commit
  └─ site/         → report HTML statis → GitHub Pages
```

- **Snapshot tiap 10 menit** (24 jam terakhir disimpan lengkap, lebih lama diringkas jadi 1 per jam di report): top 20 holder + saldo semua wallet yang dilacak (top 20 lama, dev, sniper, bundler). Inilah dasar grafik kepemilikan, jadi **saldo holder selalu akurat** walaupun transaksi di-sampling.
- **Transaksi**: diprioritaskan transaksi dari top holder/dev/sniper yang saldonya berubah, lalu transaksi baru token. Kalau lebih banyak dari jatah kredit, diambil sebagian secara merata (sampling). Volume & jumlah buy/sell tetap lengkap dari DexScreener. Persentase cakupan ditampilkan di report.
- **Data historis**: report hanya bisa menampilkan periode sejak monitoring berjalan. Saat token baru ditambahkan, transaksi `backfill_hours` jam terakhir ikut diambil, tapi snapshot holder per jam tidak bisa dibuat mundur.

## Pengaman kredit Helius

Paket gratis = 1 juta kredit/bulan (1 kredit per panggilan RPC standar, 10 kredit untuk hitung holder per 1000 akun).

- Setiap jalan, collector menghitung jatah = (sisa kredit bulan ini − cadangan 10%) ÷ sisa jumlah jalan di bulan ini (`runs_per_hour` × sisa jam), dibatasi `max_credits_per_run`. Jatah dibagi rata ke semua token.
- Kalau jatah habis di tengah jalan, sisa transaksi dilewati dan dicatat; jam berikutnya lanjut normal. **Kredit tidak akan habis sebelum akhir bulan.**
- Pemakaian bulan ini, pemakaian jalan terakhir, dan proyeksi sebulan tampil di pojok kanan atas report.
- Gambaran kasar: jatah ~1.250 kredit/jam dibagi 6 jalan ≈ 200 kredit per 10 menit. Snapshot holder memakan ~6 kredit per token per jalan, sisanya untuk transaksi. Total kredit per bulan sama saja dengan jadwal per jam; yang berubah hanya datanya lebih sering diperbarui. Token yang lebih ramai dari jatah akan di-sampling.

Kalau `HELIUS_API_KEY` belum diisi, collector memakai RPC publik (lebih lambat, jatah dibatasi 400 panggilan/jam) supaya report tetap jalan.

## Hal yang perlu diketahui

- **Jadwal GitHub bisa telat** beberapa menit, dan untuk jadwal tiap 10 menit kadang ada jalan yang dilewati GitHub saat sibuk. Ini normal; jalan berikutnya mengambil semua transaksi yang tertinggal.
- **Repo publik + report publik**: siapa pun yang tahu link bisa membuka report. Kalau ingin privat, pilihannya GitHub Pro (Pages untuk repo privat) atau VPS.
- GitHub menonaktifkan jadwal di repo publik yang tidak ada aktivitas 60 hari. Karena bot commit data tiap 10 menit, ini seharusnya tidak terjadi; kalau terjadi, buka tab Actions dan klik **Enable workflow**.
- PnL memakai metode **harga rata-rata** dari transaksi yang tercatat sejak monitoring dimulai (`keep_days` hari). ⚠ berarti saldo wallet lebih besar dari yang tercatat dibeli, jadi PnL masih perkiraan. 📨 berarti wallet menerima token lewat transfer (modal = harga pasar saat diterima).
- Dev/sniper/bundler dideteksi dari transaksi pembuatan token (maks. 15.000 transaksi ke belakang, dicari bertahap). Kalau token sudah terlalu tua, isi `dev:` di `config.yml`.
- Swap yang nilainya tidak bisa dihitung dari aliran SOL/USDC/USDT/quote pair dinilai dengan harga pasar saat data diambil (ditandai `*`).
- Bukan saran investasi.

## Pengaturan (`config.yml` bagian `settings`)

| Kunci | Default | Arti |
|---|---|---|
| `monthly_credit_limit` | 1000000 | Kuota kredit Helius per bulan |
| `credit_reserve_pct` | 10 | Cadangan yang tidak dipakai |
| `runs_per_hour` | 6 | Jumlah jalan per jam, harus cocok dengan cron di workflow |
| `max_credits_per_run` | 1000 | Batas atas kredit per jalan |
| `retail_max_usd` / `whale_min_usd` | 500 / 5000 | Batas ukuran transaksi |
| `fresh_min_usd` / `fresh_max_age_hours` | 100 / 24 | Kriteria fresh wallet |
| `backfill_hours` | 6 | Riwayat yang diambil saat token baru ditambahkan |
| `report_days` | 7 | Rentang data di report (makin besar, file makin berat) |
| `keep_days` | 60 | Lama data mentah disimpan |
| `holder_count_every_hours` | 6 | Interval hitung jumlah holder (0 = mati) |

## Pengembangan & pengujian

```bash
pip install -r requirements.txt pytest
python -m pytest                              # parser diuji dengan transaksi mainnet asli + simulasi ujung ke ujung
python scripts/simulate.py --hours 72 --out /tmp/sim   # demo report dengan data simulasi
cd /tmp/sim/site && python -m http.server              # buka http://localhost:8000
```

Struktur:

| Path | Isi |
|---|---|
| `monitor/collect.py` | Pengumpul data berkala + pengaman kredit |
| `monitor/parser.py` | Mengubah transaksi menjadi buy/sell/transfer |
| `monitor/build.py` | PnL, cluster, fresh wallet → JSON untuk report |
| `web/` | Report HTML (index.html, app.js, style.css, Chart.js) |
| `data/` | Data hasil pengumpulan (di-commit otomatis oleh bot) |
| `.github/workflows/monitor.yml` | Jadwal tiap 10 menit + deploy ke Pages |
