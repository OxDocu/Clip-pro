"""Penganalisa brief campaign Clippo.

Membaca teks brief (dari halaman campaign, Google Sheet, atau dokumen)
dan menerjemahkannya jadi aturan terstruktur (aturan.json) yang bisa
dieksekusi mesin produksi + dicek manusia sebelum produksi jalan:

    - durasi klip (min/maks detik)
    - produk wajib dibahas + batas detik produk harus masuk
    - hook wajib dalam N detik pertama
    - larangan keras (angka, overclaim, brand lain, footage luar, ...)
    - peringatan kuning (mis. larangan software AI/Opus Clip -> keputusan
      operator, BUKAN blokir otomatis)
    - daftar Do & Don't, angle wajib, keyword persona, hashtag, tag

Ekstraksi utama berbasis pola teks (deterministik, offline). Bila
Gemini dikonfigurasi (lihat gemini_client.py — blok `gemini:` di
config.yaml atau env GEMINI_API_KEY), hasil diperkaya analisa Gemini;
kegagalan Gemini tidak menggagalkan analisa pola.
"""

from __future__ import annotations

import json
import re
from pathlib import Path


def _cari_pola(teks: str, pola: str):
    return re.search(pola, teks, re.IGNORECASE)


def _daftar_baris(teks: str, penanda_awal: str) -> list[str]:
    """Ambil baris-baris bullet setelah baris penanda (mis. 'Do' / "Don't")."""
    baris = teks.splitlines()
    hasil, aktif = [], False
    for b in baris:
        bersih = b.strip().strip(":").lower()
        if bersih == penanda_awal.lower():
            aktif = True
            continue
        if aktif:
            if not bersih:
                if hasil:
                    break
                continue
            if re.match(r"^[#A-Z][^a-z]{3,}$", b.strip()) and len(hasil) > 2:
                break  # judul section baru
            item = re.sub(r"^[•\-\*\d\.\)\s]+", "", b).strip()
            if item:
                hasil.append(item)
    return hasil


def pecah_momen_wajib(item: str) -> list[str]:
    """Pisahkan satu baris momen/footage menjadi item-item individual."""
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
    """Normalisasi daftar momen lama dan hasil ekstraksi baru."""
    hasil: list[str] = []
    for item in daftar or []:
        for momen in pecah_momen_wajib(str(item)):
            if momen not in hasil:
                hasil.append(momen)
    return hasil


def analisa_pola(teks: str) -> dict:
    t = teks
    aturan: dict = {"larangan": [], "peringatan": [], "do": [], "dont": []}

    # --- Durasi: prioritas label klip/video agar tidak tertukar
    # dengan durasi pembahasan produk. ---
    m = _cari_pola(
        t,
        r"(?:durasi\s+(?:konten|klip|video)|durasi\s*:|minimal(?:\s+video)?\s+berdurasi)"
        r"[^\d]{0,30}(\d+)\s*[-–]\s*(\d+)\s*detik")
    if not m:
        m = _cari_pola(t, r"(\d+)\s*[-–]\s*(\d+)\s*detik")
    if m:
        aturan["durasi_detik"] = {"min": int(m.group(1)), "maks": int(m.group(2))}
    m = _cari_pola(t, r"minimal(?:\s+video)?\s+berdurasi\s+(\d+)\s*detik")
    if m:
        aturan.setdefault("durasi_detik", {})["min_eksplisit"] = int(m.group(1))

    # --- Aturan produk ---
    for pola in (r"maks(?:imal)?\s*(?:video\s*)?prod\w*\s*masuk\s*di\s*detik\s*(\d+)",
                 r"maks\s*detik\s*(\d+)\s*sudah\s*bahas",
                 r"maksimal\s*detik\s*(\d+)"):
        m = _cari_pola(t, pola)
        if m:
            aturan["produk_masuk_maks_detik"] = int(m.group(1))
            break
    if _cari_pola(
            t,
            r"wajib\s*:?\s*ada\s*pembahasan\s*produk"
            r"|isi\s*clip\s*wajib\s*fokus.*produk"
            r"|pembahasan\s+produk\s+(?:wajib|harus)"
            r"|produk\s+(?:wajib|harus)\s+dibahas"):
        aturan["produk_wajib_dibahas"] = True

    if _cari_pola(
            t,
            r"(?:pembahasan\s+produk|produk).{0,100}?"
            r"(?:di|pada)\s+(?:bagian\s+)?akhir"):
        aturan["produk_posisi"] = "akhir"
    m = _cari_pola(
        t,
        r"(?:durasi\s+(?:pembahasan\s+)?produk|pembahasan\s+produk).{0,120}?"
        r"(?:minimal|min\.?|selama|durasi)?\s*(\d+)\s*[-–]\s*(\d+)\s*detik")
    if not m:
        m = _cari_pola(
            t,
            r"(?:minimal|min\.?)\s+(?:durasi\s+)?(?:produk\s+)?(?:adalah\s+)?"
            r"(\d+)\s*[-–]\s*(\d+)\s*detik")
    if m:
        aturan["produk_durasi_detik"] = {
            "min": int(m.group(1)), "maks": int(m.group(2))}

    nama_produk = []
    for baris in t.splitlines():
        m = _cari_pola(
            baris,
            r"(?:produk\s+yang\s+ditampilkan|tampilkan\s+produk"
            r"(?:\s+yang\s+sesuai\s+pembahasan)?)\s*:\s*(.+?)(?:\.\s|$)")
        if m:
            nama_produk.extend(re.split(
                r"\s+(?:dan/atau|atau)\s+", m.group(1).strip().rstrip(".;")))
    for m in re.finditer(
            r"(?im)^\s*produk\s+yang\s+ditampilkan\s*:?\s*$"
            r"((?:\r?\n\s*[-•]\s*.+)+)", t):
        nama_produk.extend(
            re.sub(r"^\s*[-•]\s*", "", item).strip().rstrip(".;")
            for item in m.group(1).splitlines() if item.strip())
    aturan["produk_nama"] = list(dict.fromkeys(
        nama.strip().rstrip(".;") for nama in nama_produk if nama.strip()))

    if _cari_pola(
            t,
            r"jangan\s+(?:hard\s+selling|hard\s+sell)"
            r"|(?:hard\s+selling|hard\s+sell)\s+(?:dilarang|tidak\s+diperbolehkan)"
            r"|dilarang\s+(?:hard\s+selling|hard\s+sell)"):
        aturan["hard_selling_dilarang"] = True
    if _cari_pola(
            t,
            r"(?:isi\s+(?:clip|konten)\s+)?hard\s+selling\s+(?:wajib|harus)"
            r"|hard\s+selling\s+(?:adalah\s+)?wajib"
            r"|wajib.{0,40}hard\s+selling"):
        aturan["hard_selling_wajib"] = True

    # --- Hook wajib dan batas waktu hook ---
    m = _cari_pola(
        t,
        r"hook\s+wajib\s*:?\s*(?:\r?\n\s*)?[\"“]([^\"”]+)[\"”]")
    if m:
        aturan["hook_wajib"] = m.group(1).strip()
    if "hook_wajib" not in aturan:
        m = _cari_pola(t, r"(?im)^\s*HOOK\s+WAJIB\s*:?\s*(.+?)\s*$")
        if m:
            kandidat = m.group(1).strip().strip("\"“”")
            if kandidat:
                aturan["hook_wajib"] = kandidat
        if "hook_wajib" not in aturan:
            m = _cari_pola(
                t,
                r"(?is)^\s*HOOK\s+WAJIB\s*:?\s*$\s*[\"“]?([^\"”\r\n]+)")
            if m:
                aturan["hook_wajib"] = m.group(1).strip().rstrip(".")
                if not aturan["hook_wajib"].endswith("."):
                    aturan["hook_wajib"] += "."

    # --- Momen/footage wajib ---
    momen_wajib: list[str] = []
    for nama_section in ("Momen wajib", "MOMEN WAJIB",
                         "MATERI CERITA/FOOTAGE", "FOOTAGE WAJIB"):
        momen_wajib.extend(_daftar_baris(t, nama_section))

    if not momen_wajib:
        m = _cari_pola(
            t,
            r"(?is)^\s*(?:MATERI CERITA/FOOTAGE|FOOTAGE/[\w ]*|"
            r"MOMEN WAJIB)\s*:?\s*$"
            r"((?:(?!^\s*(?:HOOK|PRODUK|JANGAN|DO|DON'T|DONT|"
            r"ATURAN|HASHTAG)\b).*\r?\n?)*)")
        if m:
            for b in m.group(1).splitlines():
                item = re.sub(r"^\s*[•\-*]\s*", "", b).strip()
                if item:
                    item = re.sub(r"\s*[.;]\s*$", "", item).strip()
                    momen_wajib.append(item)

    # Pola format eksplisit: "- momen ..." atau "Momen wajib: ..."
    for m in re.finditer(
            r"(?im)^\s*(?:momen\s+wajib|footage\s+wajib)\s*:?\s*(.+?)\s*$", t):
        item = re.sub(r"^[•\-*]\s*", "", m.group(1)).strip()
        if item:
            momen_wajib.append(item)

    # Pisahkan daftar koma/titik koma dalam satu baris menjadi momen
    # individual agar scorer tidak menerima satu frasa gabungan.
    momen_wajib = pecah_daftar_momen_wajib(momen_wajib)
    if momen_wajib:
        aturan["momen_wajib"] = list(dict.fromkeys(momen_wajib))
    m = _cari_pola(t, r"hook\s*(?:yang\s*menarik\s*)?(?:dalam\s*)?(\d+)\s*detik\s*pertama")
    if m:
        aturan["hook_maks_detik"] = int(m.group(1))

    # --- Larangan keras yang bisa dicek mesin ---
    cek_larangan = [
        ("sebut_angka", r"menyebutkan\s+angka|menyebut\s+angka",
         "Dilarang menyebutkan angka di dalam video"),
        ("overclaim", r"overclaim",
         "Dilarang overclaim"),
        ("brand_lain_tampil", r"(?:membahas|menyebutkan)\s+brand\s+lain|brand\s+lain",
         "Dilarang membahas/menyerang brand lain"),
        ("footage_di_luar_materi", r"footage\s+dari\s+influencer\s+lain|di\s*luar\s*materi",
         "Dilarang memakai footage di luar materi yang disediakan"),
        ("reupload_tanpa_edit", r"reupload.*tanpa\s+editing|re-upload.*tanpa",
         "Dilarang reupload tanpa editing tambahan"),
        ("hapus_keranjang", r"menghilangkan\s+keranjang",
         "Dilarang menghilangkan keranjang selama campaign berjalan"),
        ("bahas_di_luar_materi", r"dilarang\s+clip\s+membahas\s+di\s+luar\s+materi",
         "Dilarang membahas di luar materi"),
        ("ubah_konteks", r"mengubah\s+(?:makna|konteks|konteks\s+obrolan)"
         r"|ubah\s+konteks",
         "Dilarang mengubah konteks atau makna percakapan"),
        ("hook_menyerang_vulgar_sensitif",
         r"hook\s+(?:menyerang|vulgar|sensitif)"
         r"|membuat\s+narasi\s+(?:provokatif|clickbait)"
         r"|hook.*(?:menyerang|vulgar|sensitif)",
         "Dilarang membuat hook menyerang, vulgar, atau sensitif"),
        ("bahas_kompetitor",
         r"brand\s+kompetitor|membahas\s+(?:brand\s+)?kompetitor",
         "Dilarang membahas brand kompetitor"),
        ("wajah_anak_orang_lain",
         r"wajah\s+anak\s+orang\s+lain|anak\s+orang\s+lain",
         "Dilarang memakai wajah anak orang lain"),
        ("clickbait_berlebihan",
         r"clickbait|narasi\s+provokatif",
         "Dilarang membuat narasi provokatif/clickbait berlebihan"),
    ]
    for kode, pola, pesan in cek_larangan:
        if _cari_pola(t, pola):
            aturan["larangan"].append({"kode": kode, "pesan": pesan})

    # --- Peringatan: campaign melarang software editing AI ---
    if _cari_pola(t, r"opus\s*clip|software\s+editing\s+ai|menggunakan\s+ai/"):
        aturan["peringatan"].append({
            "level": "kuning",
            "kode": "larangan_ai",
            "pesan": ("Brief melarang AI/Opus Clip editing software. "
                      "Pemilihan dan perenderan otomatis di aplikasi ini "
                      "dapat melanggar aturan campaign; gunakan hanya alur "
                      "manual yang diizinkan campaign."),
        })

    # --- Gabung antar sumber ---
    if _cari_pola(t, r"jangan\s+digabung"):
        aturan["gabung_antar_sumber"] = False

    # --- Do & Don't ---
    aturan["do"] = _daftar_baris(t, "Do")
    aturan["dont"] = _daftar_baris(t, "Don't") or _daftar_baris(t, "Dont")

    # --- Angle wajib & keyword persona (blok teks bebas) ---
    m = _cari_pola(t, r"angle\s+konten\s+yang\s+disarankan\s*:?\n((?:\s*[-•].*\n?)+)")
    if m:
        aturan["angle_disarankan"] = [
            re.sub(r"^\s*[-•]\s*", "", b).strip()
            for b in m.group(1).splitlines() if b.strip()]

    # --- Hashtag & tag yang tercantum di brief ---
    aturan["hashtags"] = sorted(set(re.findall(r"#\w+", t)))
    aturan["tags"] = sorted(set(re.findall(r"@[\w.]+", t)))

    return aturan


def perkaya_gemini(teks: str, aturan: dict) -> dict:
    """Opsional: minta Gemini mengekstrak angle, keyword persona, dan
    ringkasan tujuan. Pengaturan (api_key, model, enabled) dari
    gemini_client — blok `gemini:` di config.yaml / env GEMINI_API_KEY.
    Tanpa konfigurasi, aturan dikembalikan apa adanya."""
    import gemini_client
    cfg = gemini_client.muat_pengaturan()
    if not cfg["enabled"] or not cfg["api_key"]:
        return aturan
    prompt = (
        "Ekstrak dari brief campaign clipper berikut, jawab HANYA JSON: "
        '{"angle_wajib": [..], "keyword_persona": [..], "tujuan": "..", '
        '"cta": ".."}\n\n' + teks[:12000])
    try:
        aturan["gemini"] = gemini_client.panggil_json(prompt, cfg)
        aturan["gemini_model"] = cfg["model"]
    except Exception as e:  # Gemini gagal tidak boleh menggagalkan analisa
        aturan["gemini_error"] = str(e)[:200]
    return aturan


def analisa_brief(teks: str, pakai_gemini: bool = True) -> dict:
    aturan = analisa_pola(teks)
    if pakai_gemini:
        aturan = perkaya_gemini(teks, aturan)
    return aturan


def tulis_hasil(aturan: dict, folder: Path, nama_campaign: str = "") -> tuple[Path, Path]:
    folder.mkdir(parents=True, exist_ok=True)
    p_json = folder / "aturan.json"
    p_json.write_text(json.dumps(aturan, indent=2, ensure_ascii=False),
                      encoding="utf-8")

    baris = [f"# Ringkasan Brief — {nama_campaign}", "",
             "Periksa ringkasan ini sebelum produksi jalan.", ""]
    d = aturan.get("durasi_detik")
    if d:
        baris.append(f"- Durasi klip: {d.get('min', '?')}–{d.get('maks', '?')} detik")
    if aturan.get("produk_wajib_dibahas"):
        baris.append("- Produk WAJIB dibahas di klip")
    if aturan.get("produk_nama"):
        baris.append(f"- Produk: {', '.join(aturan['produk_nama'])}")
    if aturan.get("produk_posisi") == "akhir":
        baris.append("- Pembahasan produk harus ada di bagian akhir")
    if aturan.get("produk_durasi_detik"):
        d_produk = aturan["produk_durasi_detik"]
        baris.append(
            f"- Durasi pembahasan produk: {d_produk['min']}–"
            f"{d_produk['maks']} detik")
    if aturan.get("produk_masuk_maks_detik"):
        baris.append(f"- Produk harus masuk maks detik ke-{aturan['produk_masuk_maks_detik']}")
    if aturan.get("hook_wajib"):
        baris.append(f"- Hook wajib: “{aturan['hook_wajib']}”")
    if aturan.get("hook_maks_detik"):
        baris.append(f"- Hook menarik wajib dalam {aturan['hook_maks_detik']} detik pertama")
    if aturan.get("momen_wajib"):
        baris += ["", "## Momen/footage wajib"] + \
                 [f"- {m}" for m in aturan["momen_wajib"]]
    if aturan.get("hard_selling_dilarang"):
        baris.append("- Hard selling DILARANG")
    if aturan.get("hard_selling_wajib"):
        baris.append("- Hard selling WAJIB")
    if aturan.get("gabung_antar_sumber") is False:
        baris.append("- Sumber TIDAK boleh digabung antar video")
    if aturan["larangan"]:
        baris += ["", "## Larangan keras"] + \
                 [f"- {x['pesan']}" for x in aturan["larangan"]]
    if aturan["peringatan"]:
        baris += ["", "## Peringatan (keputusan operator)"] + \
                 [f"- [{x['level']}] {x['pesan']}" for x in aturan["peringatan"]]
    if aturan.get("angle_disarankan"):
        baris += ["", "## Angle yang disarankan"] + \
                 [f"- {a}" for a in aturan["angle_disarankan"]]
    p_md = folder / "ringkasan-brief.md"
    p_md.write_text("\n".join(baris) + "\n", encoding="utf-8")
    return p_json, p_md
