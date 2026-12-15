# ClipForge

Aplikasi CLI Linux untuk ubah video 16:9 jadi klip pendek 9:16 (TikTok/Shorts/Reels), 100% offline.

## Fitur Utama

- Auto-transcribe offline (faster-whisper, bahasa Indonesia)
- Keyword detection - cari momen menarik dari transkrip
- Smart reframe multi-engine:
  - single - 1 orang (talking head, motivasi)
  - dual - 2 orang (interview)
  - multi - 3-4 orang (podcast, panel)
  - auto - deteksi otomatis
- Hook overlay - text hook 5 detik pertama (manual atau transkrip)
- Subtitle dinamis - word-by-word, gaya TikTok (.ass)
- Dictionary - auto-normalize typo Whisper + stopwords filter
- Auto-tune hardware - deteksi CPU/RAM/GPU, auto-setting
- Batch mode - proses banyak video sekaligus
- Auto-handle codec - AV1 auto-convert ke H.264

## Requirement

- OS: Linux (Ubuntu/Debian tested)
- Python: 3.12+
- FFmpeg: 8.0+
- Font: Montserrat (buat hook overlay)

## Install

    git clone https://github.com/raddenpattah/clip-pro.git
    cd clip-pro
    python3 -m venv venv
    source venv/bin/activate
    pip install -r requirements.txt
    sudo apt install fonts-montserrat
    python3 clipforge.py --probe-only

## Cara Pakai

### Single video

    python3 clipforge.py input/video.mp4
    python3 clipforge.py input/video.mp4 --engine single
    python3 clipforge.py input/video.mp4 --engine dual
    python3 clipforge.py input/video.mp4 --engine multi
    python3 clipforge.py input/video.mp4 --engine auto
    python3 clipforge.py input/video.mp4 --yes

### Batch mode

    python3 clipforge.py --batch input/ --engine multi

### Mode Project Clippo

For campaign projects with multiple source videos and a brief, use the
project workflow. Transcribe materials first, review and correct the cached
transcripts in the UI, then select and approve segments:

    python3 project.py init projects/campaign --nama "Campaign"
    python3 project.py fetch projects/campaign
    python3 project.py analyze projects/campaign
    python3 project.py transcribe projects/campaign
    python3 project_app.py

In the UI, load the project, edit transcript segments under **2a. Transkrip
dan validasi bahan**, then run **3. Pilih segmen**. Existing transcript
caches are kept and reused; transcript edits are saved to the same cache.
After editing, run `select` again because existing candidates are stale.

### Skema project.yaml v2

Project Clippo mendukung `versi_skema: 2` untuk menyimpan data campaign
lengkap: kampanye, produk, hook, bahan berperan, aturan larangan, posting,
syarat submit, checklist, dan render. File lama yang memakai `nama`,
`platform`, `sumber`, `brief`, `posting`, dan `aset` tetap terbaca tanpa
mengubah perilaku pipeline lama.

Contoh skema v2 tersedia di:

- `contoh/protabumin/project.yaml`
- `contoh/ozzaskin/project.yaml`
- `contoh/juva/project.yaml`

Validasi manifest:

    python3 project.py validate projects/campaign

### Impor campaign Clippo

Impor halaman campaign Clippo ke project skema v2 tanpa menjalankan fetch,
sehingga hasil dapat diperiksa operator sebelum bahan diunduh:

    python3 project.py import-clippo \
      https://app.clippo.id/campaigns/<id> projects/campaign

Halaman Clippo login-gated dapat diambil memakai Cookie sesi melalui
environment variable, tanpa menyimpan Cookie atau password di repository:

    export CLIPPO_COOKIE='nama_cookie=nilai_cookie'
    python3 project.py import-clippo \
      https://app.clippo.id/campaigns/<id> projects/campaign

Jika tidak memiliki akses Cookie, simpan HTML atau teks halaman lalu pilih
jalur parser yang sama:

    python3 project.py import-clippo \
      https://app.clippo.id/campaigns/<id> projects/campaign \
      --from-html campaign.html
    python3 project.py import-clippo \
      https://app.clippo.id/campaigns/<id> projects/campaign \
      --from-text campaign.txt

UI menyediakan kolom **URL campaign Clippo**, textarea **HTML/teks halaman**
(fallback login-gated), dan tombol **Impor dari Clippo**. Impor menulis
`project.yaml`, `brief.txt`, dan `ringkasan-clippo.md`, lalu menjalankan
validasi v2 otomatis. Tombol ini tidak menjalankan fetch dan tidak
join/post/submit campaign. Tebakan peran bahan yang ambigu ditempatkan di
`perlu_cek_manual` dan ditampilkan sebagai peringatan keras.

Validasi menampilkan peringatan keras untuk nama/platform/durasi kosong,
bahan wajib tanpa lokasi, produk wajib tanpa posisi/timing, caption bakar saat
AI editing dilarang, keranjang kuning tanpa batas hari, hashtag yang tidak
diisi, serta butir yang masih perlu cek manual. Field atau kode larangan yang
tidak dikenal tetap dipertahankan dan dilaporkan sebagai peringatan.

### Form manual campaign

Buka UI dengan `python3 project_app.py`, lalu buka
`http://127.0.0.1:7860` dan gunakan accordion **Form manual campaign —
Deskripsi, Brief, Angle, Bahan**. Form terstruktur menampilkan bagian
**Deskripsi**, **Panduan Campaign**, **Brief Campaign**, **Angle Konten**,
**Sumber dan Bahan Video**, **Syarat Submit**, serta **Lanjutan (opsional)**.
Isi field tanpa fetch atau unduhan. Hashtag/tag menerima pemisah baris,
spasi, atau koma, menambahkan `#`/`@` bila belum ada, dan menghapus duplikat.
Pada **Sumber dan Bahan Video**, gunakan dropdown berlabel manusia untuk
peran, jenis link, dan cara pakai; centang **Wajib**, tekan **+ Tambah baris
bahan** untuk baris baru, atau **Hapus baris** untuk menghapusnya. Isian
utama per baris adalah label, peran, jenis link, URL/path, dan Wajib. Field
cara pakai dan detail tambahan tersedia di **Detail bahan (opsional)**.

Pada bagian **Deskripsi**, posisi produk dan batas masuk produk dilengkapi
dengan **Durasi produk min/maks (detik)**. Ini berbeda dari durasi campaign
min/maks yang ada di **Brief Campaign**.

Field produksi utama tampil di bagian atas. Bayaran, kualitas, alias,
spark/QR, opsi produk lainnya, detail brief/angle, dan perlu cek manual
ditempatkan di **Lanjutan (opsional)** yang tertutup secara default; nilainya
dari project.yaml yang dimuat tetap dipertahankan bila tidak diedit.

Folder tujuan wajib diisi di dekat tombol form dan tersinkron dengan field
**Folder project** di bagian atas. Klik **Buat Project dari Form** untuk
menulis `project.yaml`, `brief.txt`, dan `ringkasan-clippo.md`; hasil validasi
termasuk peringatan keras ditampilkan sebelum operator menjalankan fetch.

Gunakan **Muat project.yaml ke form** untuk mengisi field dari project v2
yang sudah ada. Setelah diedit, simpan ulang tanpa menghilangkan field lain
yang tidak ditampilkan.

Setara CLI:

    python3 project.py form-template projects/campaign
    python3 project.py save-form projects/campaign \
      --json projects/campaign/form-campaign.json

### Ekspor potongan project tanpa reframe

Setelah segmen dipilih dan disetujui, ekspor potongan terpisah:

    python3 project.py export-pieces projects/campaign

UI menyediakan tombol **Ekspor Potongan** di samping **Render Klip**.
Potongan disimpan di `output/potongan/` dan dikelompokkan per peran
(`hook`, `isi`, `cta`, `b-roll`, `testimoni`, atau `umum/lainnya`). Ekspor
ini re-encode H.264/AAC dengan FFmpeg, menjaga dimensi/framing sumber dan
audio, tanpa scale, crop, reframe, hook overlay, atau subtitle bakar. Folder
potongan lama yang tidak dipilih dibersihkan, sedangkan file MP4 yang sudah
utuh dipertahankan dan dilewati saat ekspor ulang. File hasil gagal berukuran
0 byte otomatis dibersihkan. Untuk mempercepat percobaan pada segmen tertentu:

    python3 project.py export-pieces projects/campaign --only S07,S08

Ekspor menggunakan input seeking (`-ss` sebelum `-i`) agar FFmpeg tidak
mendecode seluruh bagian awal media, lalu `-t` mengunci durasi hasil setelah
re-encode. Ini menjaga batas potong tetap akurat dan mempertahankan
framing/dimensi serta rotasi metadata sumber. FFmpeg memakai preset
`faster` dan CRF 18 secara default. Preset dapat diatur di blok
`export_pieces.preset` pada `config.yaml`; `superfast` lebih cepat dengan
kompresi kurang efisien dan potensi detail lebih rendah, sedangkan `medium`
lebih lambat tetapi ukuran lebih kecil. Timeout dihitung dari durasi segmen
(default minimum 600 detik, ditambah 4x durasi) sehingga segmen panjang tidak
dipotong secara sepihak. Batas ini dapat diatur lewat `timeout_min` dan
`timeout_multiplier`. Catatan manusia ada di `output/potongan/potongan.md`, dengan
manifest JSON di `output/potongan/manifest-potongan.json`.

### Progress unduhan sumber

Saat `fetch` mengunduh HTTP, Nextcloud, atau folder Nextcloud, terminal/UI
menampilkan progress berkala yang di-flush langsung: ukuran terunduh/total,
persen, kecepatan, dan ETA bila total diketahui. Unduhan HTTP/Nextcloud yang
belum selesai disimpan sebagai file `.part` dan tidak dihitung sebagai file
hasil. Unduhan berikutnya mencoba melanjutkan dengan HTTP Range; jika server
tidak mendukung Range, unduhan dimulai dari awal. File `.part` tidak dihapus
otomatis saat gagal atau tertahan.

Contoh:

    Progress https://cloud.example/index.php/s/share/download:
    512.0 MB / 1598.4 MB (32.0%, 18.50 MB/s, ETA 59s)

Unduhan yang tidak menghasilkan byte baru selama 120 detik dianggap stall,
diakhiri dengan pesan sumber dan jumlah MB yang sudah turun. yt-dlp memakai
progress bawaan secara live (tanpa `capture_output`), sedangkan gdown tetap
menjalankan mode progress bawaan. Progress HTTP akan berprinsip berulang
setiap 5 detik atau 10 MB.

### CLI Flags

| Flag | Deskripsi |
|---|---|
| --engine {single,dual,multi,auto} | Pilih reframe engine |
| --batch FOLDER | Batch mode: proses semua video di folder |
| --yes, -y | Skip prompt interaktif |
| --no-probe | Skip hardware probe |
| --probe-only | Tampilin spec hardware, keluar |
| --force-smart | Paksa smart reframe walau CPU lemah |
| --config PATH | Custom config path |

## Config

Semua setting di config.yaml:

- clip.duration - durasi ideal klip (default: 45s)
- clip.max_clips - maksimal klip per video
- whisper.model - tiny/base/small/medium
- reframe.engine - single/dual/multi/auto
- hook.text_manual - text hook lu
- hook.position - 2=bawah, 5=tengah, 8=atas
- dictionary.enabled - auto-koreksi typo

## Struktur Project

    clip-pro/
      clipforge.py           # Main entry
      hook_builder.py        # Hook overlay
      keyword_detector.py    # Keyword detection
      dictionary_manager.py  # Normalize transkrip
      system_probe.py        # Auto-tune hardware
      face_tracker.py        # Deteksi wajah (YuNet)
      reframe_engine.py      # Crop timeline
      reframe_engines.py     # Multi-engine logic
      config.yaml            # Setting
      dictionary/            # Kamus + stopwords
      input/                 # Video input
      output/                # Hasil klip
      temp/                  # Temporary
      models/                # Model Whisper + YuNet

## Output

    output/
      video_clip01.mp4
      video_clip01_title.txt
      video_clip02.mp4
      video_clip02_title.txt

Setiap klip: 5s hook + main content.

## Troubleshooting

### Video AV1 ga bisa diproses

Auto-handle - ClipForge convert otomatis ke H.264.

### Whisper typo banyak

- Naikin whisper.model ke small/medium
- Tambahin koreksi di dictionary/kamus.json

### CPU lemah, proses lambat

- Turunin whisper.model ke tiny
- Matiin smart reframe: reframe.enabled: false

### Font Montserrat ga kedetect

    sudo apt install fonts-montserrat
    fc-cache -f -v
    fc-list | grep -i montserrat

## Roadmap

- [x] Smart reframe multi-engine
- [x] Batch mode
- [x] Auto-handle AV1
- [x] Hook customization
- [ ] UI (Gradio/Next.js)
- [ ] Preset platform (TikTok/Shorts/Reels)
- [ ] Testing (pytest)
- [ ] Docker

## Lisensi

MIT
