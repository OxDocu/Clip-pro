"""Pemilih segmen lintas file berbasis brief (mode project Clippo).

Alur operator-driven:
    select  -> baca aturan.json + transkrip semua bahan, nilai kandidat
               segmen pakai aturan brief, tulis kandidat-segmen.json/.md
    approve -> operator memilih id kandidat, ditulis ke
               segmen-terpilih.json (tidak ada render sebelum ini)

Transkrip dicache di <project>/transkrip/<namafile>.json dengan format
yang sama seperti clipforge.transcribe(): list segmen
{start, end, text, words: [{word, start, end}]}. Cache yang sudah ada
tidak pernah ditranskrip ulang.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}

MAKS_KANDIDAT = 20

KATA_TANYA = {
    "apa", "apakah", "kenapa", "mengapa", "gimana", "bagaimana",
    "kapan", "siapa", "kok", "pernah", "tahu", "tau",
}
KATA_SERU = {"wah", "nah", "stop", "jangan", "awas", "yuk", "ayo", "eh", "loh"}
KATA_JUAL = {"cek", "klik", "keranjang", "order", "beli", "cobain", "coba"}
STOPWORD_ANGLE = {
    "yang", "dan", "di", "ke", "dari", "untuk", "dengan", "setelah",
    "sebelum", "kembali", "atau", "ini", "itu", "pada", "dalam",
    "adalah", "agar", "supaya", "saat", "ketika", "bisa", "dapat",
}


def muat_stopword_repo() -> set[str]:
    """Muatan stopword Indonesia dari dictionary repo; fallback aman."""
    path = Path(__file__).resolve().parent / "dictionary" / "stopwords_id.txt"
    hasil: set[str] = set(STOPWORD_ANGLE)
    if not path.exists():
        return hasil
    for baris in path.read_text(encoding="utf-8-sig").splitlines():
        baris = baris.strip()
        if not baris or baris.startswith("#"):
            continue
        hasil.update(
            re.sub(r"[^a-z0-9]", "", token.lower())
            for token in re.split(r"[\s,]+", baris)
            if re.sub(r"[^a-z0-9]", "", token.lower())
        )
    return hasil


STOPWORD_ID = muat_stopword_repo()

# Kata bilangan Indonesia — dipakai aturan larangan "sebut_angka".
KATA_BILANGAN = {
    "nol", "satu", "dua", "tiga", "empat", "lima", "enam", "tujuh",
    "delapan", "sembilan", "sepuluh", "sebelas", "belas", "puluh",
    "ratus", "ribu", "juta", "miliar", "persen",
}


def cari_angka(teks: str) -> list[str]:
    """Kembalikan daftar penyebutan angka (digit / kata bilangan)."""
    ketemu: list[str] = []
    for token in re.findall(r"[a-z0-9%.,]+", teks.lower()):
        bersih = token.strip(".,")
        if any(c.isdigit() for c in bersih):
            ketemu.append(token)
        elif bersih in KATA_BILANGAN:
            ketemu.append(bersih)
    return ketemu


def muat_aturan(folder: Path) -> dict:
    p = Path(folder) / "aturan.json"
    if not p.exists():
        raise FileNotFoundError(
            f"{p} tidak ada — jalankan dulu: project.py analyze {folder}")
    return json.loads(p.read_text(encoding="utf-8"))


def daftar_bahan(folder: Path) -> list[Path]:
    bahan = Path(folder) / "bahan"
    if not bahan.exists():
        return []
    return sorted(p for p in bahan.iterdir()
                  if p.is_file() and p.suffix.lower() in VIDEO_EXTS)


def muat_transkrip(folder: Path, video: Path, model=None) -> list[dict]:
    """Ambil transkrip dari cache; transkrip pakai whisper bila belum ada."""
    cache_dir = Path(folder) / "transkrip"
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache = cache_dir / (video.stem + ".json")
    if cache.exists():
        return json.loads(cache.read_text(encoding="utf-8-sig"))

    import clipforge  # impor berat (cv2/faster-whisper) — ditunda sampai perlu
    from faster_whisper import WhisperModel

    if model is None:
        model = buat_model_whisper(WhisperModel, clipforge)
    segs = clipforge.transcribe(video, model)
    cache.write_text(json.dumps(segs, indent=1, ensure_ascii=False),
                     encoding="utf-8")
    return segs


def buat_model_whisper(whisper_model=None, clipforge_module=None):
    """Muat model Whisper hanya saat ada bahan yang belum punya cache."""
    if whisper_model is None:
        from faster_whisper import WhisperModel as whisper_model
    if clipforge_module is None:
        import clipforge as clipforge_module
    try:
        return whisper_model(clipforge_module.WHISPER_MODEL, device="cpu",
                             compute_type="int8", local_files_only=True)
    except Exception:
        print("Model Whisper belum ada — mengunduh dulu "
              "(sekali saja, ±150 MB) ...")
        os.environ["HF_HUB_OFFLINE"] = "0"
        return whisper_model(clipforge_module.WHISPER_MODEL, device="cpu",
                             compute_type="int8", local_files_only=False)


def format_progress_bahan(index: int, total: int, nama: str,
                          started_at: float, now: float | None = None,
                          selesai_item: bool = False,
                          cache: bool = False) -> str:
    """Formatter progress i/N untuk transcribe/select (CLI maupun UI)."""
    now = time.monotonic() if now is None else now
    elapsed = max(0.0, now - started_at)
    total = max(1, total)
    index = max(0, min(total, index))
    percent = (100.0 if selesai_item else index * 100.0 / total)
    if selesai_item:
        completed = index
        remaining_items = max(0, total - completed)
    else:
        completed = max(0, index - 1)
        remaining_items = max(0, total - completed)
    eta = 0.0
    if remaining_items and completed > 0:
        per_item = elapsed / completed
        eta = per_item * remaining_items
    elif remaining_items and elapsed > 0:
        eta = elapsed * remaining_items
    status = "cache selesai seketika" if cache else ("selesai" if selesai_item else "berjalan")
    return (f"Progress {index}/{total} — {nama}: {percent:.0f}% "
            f"| elapsed {elapsed:.0f}s | ETA ~{eta:.0f}s | {status}")


# Nama yang lebih pendek untuk pemanggil/pengujian umum.
format_progress_item = format_progress_bahan


def _cetak_heartbeat(index: int, total: int, nama: str,
                     mulai: float, interval: float = 10.0
                     ) -> tuple[threading.Thread, threading.Event]:
    """Cetak heartbeat ter-flush setiap 10 detik saat transkripsi berjalan."""
    stop = threading.Event()

    def worker() -> None:
        while not stop.wait(interval):
            print(format_progress_bahan(
                index, total, nama, mulai,
                cache=False), flush=True)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    return thread, stop


def transkrip_semua(folder: Path, model=None) -> tuple[int, int]:
    """Buat cache untuk semua bahan video tanpa menimpa cache yang ada."""
    folder = Path(folder)
    bahan = daftar_bahan(folder)
    belum_dicache = [
        video for video in bahan
        if not (folder / "transkrip" / f"{video.stem}.json").exists()
    ]
    if belum_dicache and model is None:
        model = buat_model_whisper()
    mulai = time.monotonic()
    selesai = 0
    total = len(bahan)
    for index, video in enumerate(bahan, 1):
        cache = (folder / "transkrip" / f"{video.stem}.json").exists()
        if cache:
            print(format_progress_bahan(
                index, total, video.name, mulai,
                selesai_item=True, cache=True), flush=True)
            selesai += 1
            continue
        print(format_progress_bahan(
            index, total, video.name, mulai,
            selesai_item=False), flush=True)
        heartbeat = _cetak_heartbeat(index, total, video.name, mulai)
        muat_transkrip(folder, video, model=model)
        heartbeat[1].set()
        heartbeat[0].join(timeout=0.2)
        selesai += 1
        print(format_progress_bahan(
            index, total, video.name, mulai,
            selesai_item=True), flush=True)
    return len(belum_dicache), len(bahan) - len(belum_dicache)


def perbarui_kata_segmen(seg: dict, teks: str) -> None:
    """Selaraskan label kata tanpa mengubah timing bila jumlah token tetap."""
    kata_baru = teks.split()
    kata_lama = seg.get("words") or []
    if not kata_baru:
        seg["words"] = []
        return
    if len(kata_baru) == len(kata_lama):
        seg["words"] = [
            {**word, "word": token}
            for word, token in zip(kata_lama, kata_baru)
        ]
        return

    mulai = float(seg["start"])
    selesai = float(seg["end"])
    bobot = [max(len(token), 1) for token in kata_baru]
    total = sum(bobot)
    durasi = selesai - mulai
    posisi = mulai
    words = []
    for index, (token, weight) in enumerate(zip(kata_baru, bobot)):
        akhir = (selesai if index == len(kata_baru) - 1
                 else posisi + durasi * weight / total)
        words.append({"word": token, "start": posisi, "end": akhir})
        posisi = akhir
    seg["words"] = words


def ganti_teks_transkrip(segs: list[dict], cari: str,
                         ganti: str) -> tuple[list[dict], int]:
    """Ganti teks case-insensitive pada semua segmen, lalu selaraskan kata."""
    import re

    if not cari:
        raise ValueError("Teks yang dicari tidak boleh kosong.")
    pola = re.compile(re.escape(cari), re.IGNORECASE)
    hasil = []
    jumlah = 0
    for seg in segs:
        baru = dict(seg)
        teks_baru, count = pola.subn(ganti, str(seg.get("text", "")))
        jumlah += count
        baru["text"] = teks_baru
        if count:
            perbarui_kata_segmen(baru, teks_baru)
        hasil.append(baru)
    return hasil, jumlah


def ratakan_kata(segs: list[dict]) -> list[dict]:
    kata: list[dict] = []
    for s in segs:
        kata.extend(s.get("words") or [])
    return sorted(kata, key=lambda w: w["start"])


def _norm(token: str) -> str:
    return re.sub(r"[^a-z0-9]", "", token.lower())


def _camel_split(s: str) -> list[str]:
    return [t.lower() for t in re.findall(
        r"[A-Z]+(?![a-z])|[A-Z][a-z]+|[a-z]+|\d+", s)]


def kata_kunci_produk(aturan: dict) -> list[list[str]]:
    """Frasa kata kunci produk sebagai daftar token, dari nama produk
    dan hashtag brief (mis. #KapsulIkanGabus -> 'kapsul ikan gabus')."""
    frasa: list[list[str]] = []

    def tambah(tokens: list[str]) -> None:
        tokens = [t for t in tokens if t]
        if tokens and tokens not in frasa:
            frasa.append(tokens)

    nama_produk = list(aturan.get("produk_nama") or [])
    nama_manifest = (aturan.get("produk") or {}).get("nama") or ""
    if nama_manifest:
        nama_produk.append(nama_manifest)
    for nama in nama_produk:
        tokens = nama.lower().split()
        if tokens:
            tambah(tokens)
        for token in tokens:
            if len(token) >= 3:
                tambah([token])
    for tag in aturan.get("hashtags", []):
        bagian = _camel_split(tag.lstrip("#"))
        if not bagian:
            continue
        tambah(bagian)
        # sub-frasa berurutan (mis. 'ikan gabus' dari 'kapsul ikan gabus')
        for n in range(2, len(bagian)):
            for i in range(len(bagian) - n + 1):
                tambah(bagian[i:i + n])
        for t in bagian:
            if len(t) >= 4:
                tambah([t])
    return frasa


def _cari_frasa(kata: list[dict], frasa: list[list[str]]) -> float | None:
    """Detik (absolut) penyebutan pertama frasa mana pun, atau None."""
    token = [(_norm(w["word"]), w["start"]) for w in kata]
    token = [(t, s) for t, s in token if t]
    terbaik: float | None = None
    for f in frasa:
        f = [_norm(t) for t in f]
        if not f:
            continue
        for i in range(len(token) - len(f) + 1):
            if [t for t, _ in token[i:i + len(f)]] == f:
                mulai = token[i][1]
                if terbaik is None or mulai < terbaik:
                    terbaik = mulai
                break
    return terbaik


def kata_dari_frasa(daftar: list) -> set[str]:
    """Set kata bermakna (panjang >= 4, tanpa stopword) dari daftar frasa."""
    hasil: set[str] = set()
    for kalimat in daftar or []:
        for t in re.findall(r"[a-z]+", str(kalimat).lower()):
            if len(t) >= 4 and t not in STOPWORD_ID:
                hasil.add(t)
    return hasil


def _token_bermakna_teks(teks: str) -> list[str]:
    """Kembalikan token normal yang bukan stopword repo."""
    return [
        token
        for token in (_norm(t) for t in re.findall(r"[a-z0-9]+", teks.lower()))
        if token and token not in STOPWORD_ID
    ]


def pecah_momen_wajib(item: str) -> list[str]:
    """Defensif: normalisasi item momen lama dari aturan.json."""
    teks = str(item or "").strip()
    teks = re.sub(r"^[•\-\*\d\.\)\s]+", "", teks).strip()
    for _ in range(3):
        lama = teks
        teks = re.sub(
            r"^(?:pilih\s+momen\s+yang\s+nyambung|"
            r"footage\s+wajib(?:\s+dimasukkan)?|momen\s+wajib|"
            r"dimasukkan)\s*:?\s*",
            "",
            teks,
            flags=re.IGNORECASE,
        ).strip()
        if teks == lama:
            break

    hasil: list[str] = []
    for pecahan in re.split(r"\s*[;,]\s*", teks):
        bersih = re.sub(r"^[•\-\*\d\.\)\s]+", "", pecahan).strip()
        bersih = re.sub(r"\s*[.;,]+\s*$", "", bersih).strip()
        if bersih:
            hasil.append(bersih)
    return hasil


def pecah_daftar_momen_wajib(daftar: list) -> list[str]:
    hasil: list[str] = []
    for item in daftar or []:
        for momen in pecah_momen_wajib(str(item)):
            if momen not in hasil:
                hasil.append(momen)
    return hasil


def cocokan_momen_wajib(dalam: list[dict], daftar_momen: list) -> list[str]:
    """Cari momen wajib dengan kata bermakna; tidak bergantung urutan sempurna."""
    teks = " ".join(str(w.get("word", "")) for w in dalam)
    teks_token = _token_bermakna_teks(teks)
    teks_set = set(teks_token)
    cocok: list[str] = []
    for frasa_text in pecah_daftar_momen_wajib(daftar_momen):
        frasa_token = _token_bermakna_teks(frasa_text)
        if not frasa_token:
            continue
        panjang = len(frasa_token)
        exact = any(
            teks_token[i:i + panjang] == frasa_token
            for i in range(len(teks_token) - panjang + 1)
        )
        irisan = teks_set.intersection(frasa_token)
        rasio = len(irisan) / panjang
        if exact or (panjang == 1 and rasio >= 1) or (
                rasio >= 0.5 and len(irisan) >= 1):
            cocok.append(frasa_text)
    return cocok


def kata_angle(aturan: dict) -> set[str]:
    return kata_dari_frasa(aturan.get("angle_disarankan", []))


def himpunan_skor(aturan: dict) -> tuple[set[str], set[str]]:
    """(kata angle, kata persona) untuk penilaian segmen.

    Kata angle = pola offline (angle_disarankan) DIGABUNG angle_wajib
    hasil Gemini bila ada. Kata persona = keyword_persona hasil Gemini.
    Tanpa blok "gemini" di aturan.json, hasilnya sama seperti pola saja.
    """
    gemini = aturan.get("gemini") or {}
    angle = kata_angle(aturan) | kata_dari_frasa(gemini.get("angle_wajib", []))
    persona = kata_dari_frasa(gemini.get("keyword_persona", []))
    return angle, persona


def rentang_durasi(aturan: dict) -> tuple[float, float]:
    d = aturan.get("durasi_detik") or {}
    minimum = float(d.get("min") or 0)
    if d.get("min_eksplisit"):
        minimum = max(minimum, float(d["min_eksplisit"]))
    maksimum = float(d.get("maks") or 180)
    return minimum, maksimum


def nilai_kandidat(kata: list[dict], mulai: float, selesai: float,
                   aturan: dict, frasa_produk: list[list[str]],
                   angle: set[str], persona: set[str] | None = None) -> dict | None:
    """Nilai satu kandidat segmen. None = ditolak aturan keras brief."""
    durasi = selesai - mulai
    min_d, maks_d = rentang_durasi(aturan)
    if durasi < min_d or durasi > maks_d:
        return None

    dalam = [w for w in kata if w["start"] >= mulai and w["end"] <= selesai + 0.05]
    if not dalam:
        return None
    teks = " ".join(w["word"] for w in dalam)

    larangan = {l.get("kode") for l in aturan.get("larangan", [])}
    produk_wajib = bool(aturan.get("produk_wajib_dibahas")
                        or (aturan.get("produk") or {}).get("wajib_disebut"))
    maks_produk = aturan.get("produk_masuk_maks_detik")
    hook_detik = float(aturan.get("hook_maks_detik") or 5)
    posisi_produk_akhir = aturan.get("produk_posisi") == "akhir"

    skor = 0.0
    alasan: list[str] = []

    pertama = _cari_frasa(dalam, frasa_produk)
    produk_ke: float | None = None
    if pertama is not None:
        produk_ke = pertama - mulai
        if (not posisi_produk_akhir and maks_produk is not None
                and produk_ke > float(maks_produk)):
            if produk_wajib:
                alasan.append(
                    f"DITOLAK: produk baru disebut detik ke-{produk_ke:.0f} "
                    f"(batas {maks_produk} detik)")
                return {"ditolak": True, "alasan": alasan}
            skor -= 15
            alasan.append(
                f"Produk disebut lambat: detik ke-{produk_ke:.0f} "
                f"(batas {maks_produk}) (-15)")
        else:
            if posisi_produk_akhir:
                alasan.append(
                    f"Produk disebut di segmen isi detik ke-{produk_ke:.0f}; "
                    "mode akhir tidak memberi bonus produk")
            else:
                skor += 10
                alasan.append(f"Produk disebut di detik ke-{produk_ke:.0f} (+10)")
    elif produk_wajib and not posisi_produk_akhir:
        return {"ditolak": True,
                "alasan": ["DITOLAK: produk tidak dibahas sama sekali"]}
    elif posisi_produk_akhir:
        alasan.append("Produk direncanakan di bagian akhir: segment isi boleh tanpa penyebutan produk")

    # Hook: kata tanya / seruan / angle di detik-detik pertama
    awal = {_norm(w["word"]) for w in dalam
            if w["start"] - mulai <= hook_detik}
    if awal & KATA_TANYA:
        skor += 3
        alasan.append("Hook: ada kata tanya di awal (+3)")
    if awal & KATA_SERU:
        skor += 2
        alasan.append("Hook: ada kata seruan/ajakan di awal (+2)")
    hook_angle = awal & angle
    if hook_angle:
        tambah = min(2, len(hook_angle))
        skor += tambah
        alasan.append(f"Hook: kata angle di awal: {sorted(hook_angle)} (+{tambah})")

    # Kecocokan hook wajib persis.
    hook_wajib = str(aturan.get("hook_wajib") or "").strip()
    teks_norm = re.sub(r"[^a-z0-9]+", " ", teks.lower()).strip()
    if hook_wajib:
        hook_norm = re.sub(r"^\s*persis\s*:?\s*", "", hook_wajib.lower())
        hook_norm = re.sub(r"[^a-z0-9]+", " ", hook_norm).strip()
        if hook_norm and hook_norm in teks_norm:
            skor += 10
            alasan.append("Hook wajib cocok persis dalam teks segmen (+10)")
        elif hook_norm:
            kata_hook = kata_dari_frasa([hook_wajib])
            kata_teks = {_norm(w["word"]) for w in dalam}
            cocok_hook = kata_hook & kata_teks
            if len(cocok_hook) >= 2:
                tambah = min(6, 2 + len(cocok_hook))
                skor += tambah
                alasan.append(
                    f"Hook wajib mirip: {sorted(cocok_hook)[:6]} (+{tambah})")

    # Kecocokan dengan daftar momen/footage wajib.
    frasa_momen = cocokan_momen_wajib(
        dalam, aturan.get("momen_wajib", []))
    if frasa_momen:
        tambah = min(12, 6 + max(0, len(frasa_momen) - 1) * 3)
        skor += tambah
        alasan.append(
            f"Momen wajib cocok: {frasa_momen[:6]} (+{tambah})")

    # Kecocokan angle di seluruh segmen
    semua = {_norm(w["word"]) for w in dalam}
    cocok = semua & angle
    if cocok:
        tambah = min(5, len(cocok))
        skor += tambah
        alasan.append(f"Angle cocok: {sorted(cocok)[:6]} (+{tambah})")

    # Kecocokan persona (keyword persona dari Gemini, bila ada)
    if persona:
        cocok_persona = semua & persona
        if cocok_persona:
            tambah = min(3, len(cocok_persona))
            skor += tambah
            alasan.append(
                f"Persona cocok: {sorted(cocok_persona)[:6]} (+{tambah})")

    # Isyarat hard selling
    jual = semua & KATA_JUAL
    if jual:
        tambah = min(3, len(jual))
        if aturan.get("hard_selling_dilarang"):
            penalti = 5 * len(jual)
            skor -= penalti
            alasan.append(
                f"Hard selling terdeteksi: {sorted(jual)} — dilarang brief "
                f"(-{penalti})")
        else:
            skor += tambah
            alasan.append(f"Hard selling: {sorted(jual)} (+{tambah})")

    # Penalti angka terucap
    if "sebut_angka" in larangan:
        angka = cari_angka(teks)
        if angka:
            skor -= 4 * len(angka)
            alasan.append(
                f"Angka terucap {angka} — dilarang brief (-{4 * len(angka)})")

    jumlah_kata = len(re.findall(r"[a-z0-9]+", teks.lower()))
    if jumlah_kata < 8:
        skor -= 5
        alasan.append(f"Transkrip pendek ({jumlah_kata} kata) (-5)")
    kata_unik = {_norm(w["word"]) for w in dalam if _norm(w["word"])}
    if kata_unik:
        rasio_unik = len(kata_unik) / max(1, jumlah_kata)
        if jumlah_kata >= 4 and rasio_unik < 0.35:
            skor -= 6
            alasan.append("Transkrip berulang/garbled — penalti -6")

    if 20 <= durasi <= 90:
        skor += 2
        alasan.append("Durasi nyaman 20-90 detik (+2)")

    return {"ditolak": False, "skor": round(skor, 1), "alasan": alasan,
            "produk_ke": (round(produk_ke, 1) if produk_ke is not None else None)}


def buat_kandidat(segs: list[dict], aturan: dict,
                  frasa_produk: list[list[str]], angle: set[str],
                  persona: set[str] | None = None) -> list[dict]:
    """Semua kandidat dari satu file, dari batas segmen kalimat."""
    kata = ratakan_kata(segs)
    min_d, maks_d = rentang_durasi(aturan)
    hasil: list[dict] = []
    for i, seg in enumerate(segs):
        mulai = float(seg["start"])
        # segmen tunggal kepanjangan: potong di batas kata <= maks
        if float(seg["end"]) - mulai > maks_d:
            dalam_batas = [w for w in kata
                           if w["start"] >= mulai and w["end"] <= mulai + maks_d]
            if dalam_batas:
                nilai = nilai_kandidat(kata, mulai, float(dalam_batas[-1]["end"]),
                                       aturan, frasa_produk, angle, persona)
                if nilai and not nilai.get("ditolak"):
                    hasil.append({"mulai": mulai,
                                  "selesai": float(dalam_batas[-1]["end"]),
                                  **nilai})
            continue
        for j in range(i, len(segs)):
            selesai = float(segs[j]["end"])
            if selesai - mulai > maks_d:
                break
            if selesai - mulai < min_d:
                continue
            nilai = nilai_kandidat(kata, mulai, selesai, aturan,
                                   frasa_produk, angle, persona)
            if nilai and not nilai.get("ditolak"):
                hasil.append({"mulai": mulai, "selesai": selesai, **nilai})
    return hasil


def _tumpang_tindih(a: dict, b: dict) -> float:
    lo = max(a["mulai"], b["mulai"])
    hi = min(a["selesai"], b["selesai"])
    if hi <= lo:
        return 0.0
    return (hi - lo) / min(a["selesai"] - a["mulai"],
                           b["selesai"] - b["mulai"])


def buang_tumpang_tindih(kandidat: list[dict]) -> list[dict]:
    """Jaga kandidat berurutan; untuk setiap bahan, buang overlap >50%.

    Masukan diasumsikan sudah diurutkan skor tertinggi. Urutan skor tertinggi
    dipertahankan agar kandidat duplikat yang lebih lemah dibuang.
    """
    terpilih: list[dict] = []
    for k in kandidat:
        if any(k["file"] == t["file"] and
               _tumpang_tindih(k, t) > 0.5
               for t in terpilih):
            continue
        terpilih.append(k)
    return terpilih


dedupe_overlap = buang_tumpang_tindih


def pilih_kandidat(folder: Path, model=None) -> list[dict]:
    """Jalankan pemilihan untuk semua bahan; tulis kandidat-segmen.*"""
    folder = Path(folder)
    aturan = muat_aturan(folder)
    frasa = kata_kunci_produk(aturan)
    angle, persona = himpunan_skor(aturan)

    semua: list[dict] = []
    bahan = daftar_bahan(folder)
    mulai = time.monotonic()
    for i, video in enumerate(bahan, 1):
        cache_ada = (folder / "transkrip" / f"{video.stem}.json").exists()
        print(format_progress_bahan(
            i, len(bahan), video.name, mulai,
            selesai_item=cache_ada, cache=cache_ada), flush=True)
        segs = muat_transkrip(folder, video, model=model)
        teks_segs = {round(float(s["start"]), 2): s.get("text", "") for s in segs}
        for k in buat_kandidat(segs, aturan, frasa, angle, persona):
            cuplikan = " ".join(
                t for st, t in sorted(teks_segs.items())
                if k["mulai"] - 0.1 <= st < k["selesai"]).strip()
            semua.append({
                "file": video.name,
                "mulai": round(k["mulai"], 2),
                "selesai": round(k["selesai"], 2),
                "durasi": round(k["selesai"] - k["mulai"], 1),
                "skor": k["skor"],
                "produk_ke": k["produk_ke"],
                "alasan": k["alasan"],
                "cuplikan": cuplikan[:180],
            })
        print(format_progress_bahan(
            i, len(bahan), video.name, mulai,
            selesai_item=True), flush=True)

    # Buang tumpang tindih per file (pertahankan skor tertinggi)
    semua.sort(key=lambda k: -k["skor"])
    terpilih = buang_tumpang_tindih(semua)[:MAKS_KANDIDAT]

    for i, k in enumerate(terpilih, 1):
        k["id"] = f"S{i:02d}"
    terpilih = [{**{"id": k["id"]}, **{kk: vv for kk, vv in k.items() if kk != "id"}}
                for k in terpilih]

    (folder / "kandidat-segmen.json").write_text(
        json.dumps(terpilih, indent=2, ensure_ascii=False), encoding="utf-8")
    (folder / "kandidat-segmen.md").write_text(
        _kandidat_md(folder, terpilih), encoding="utf-8")
    marker = folder / ".kandidat-transkrip-basi"
    if marker.exists():
        marker.unlink()
    return terpilih


def _fmt_detik(d: float) -> str:
    m, s = divmod(int(d), 60)
    return f"{m:02d}:{s:02d}"


def _kandidat_md(folder: Path, kandidat: list[dict]) -> str:
    baris = [f"# Kandidat Segmen — {folder.name}", "",
             "Pilih id yang disetujui, lalu jalankan:",
             f"`python3 project.py approve {folder.name} S01,S03`", ""]
    if not kandidat:
        baris.append("Tidak ada kandidat yang lolos aturan brief.")
    for k in kandidat:
        baris.append(
            f"## {k['id']} — skor {k['skor']} — {k['file']} "
            f"{_fmt_detik(k['mulai'])}–{_fmt_detik(k['selesai'])} "
            f"({k['durasi']} detik)")
        for a in k["alasan"]:
            baris.append(f"- {a}")
        baris.append(f"> {k['cuplikan']}")
        baris.append("")
    return "\n".join(baris)


def setujui(folder: Path, ids: list[str]) -> list[dict]:
    """Tulis segmen-terpilih.json dari id kandidat yang disetujui operator."""
    folder = Path(folder)
    p = folder / "kandidat-segmen.json"
    if not p.exists():
        raise FileNotFoundError(
            f"{p} tidak ada — jalankan dulu: project.py select {folder}")
    kandidat = {k["id"]: k for k in json.loads(p.read_text(encoding="utf-8"))}
    tidak_dikenal = [i for i in ids if i not in kandidat]
    if tidak_dikenal:
        raise ValueError(f"Id kandidat tidak dikenal: {tidak_dikenal}")
    terpilih = [kandidat[i] for i in ids]
    (folder / "segmen-terpilih.json").write_text(
        json.dumps({"terpilih": terpilih}, indent=2, ensure_ascii=False),
        encoding="utf-8")
    return terpilih
