#!/usr/bin/env python3
"""Tampilan web lokal untuk mode project Clippo (clip-pro).

Jalankan:  python project_app.py   lalu buka http://127.0.0.1:7860
Semua tombol memanggil perintah yang sama dengan CLI project.py.
Proses lama (unduh bahan, cari segmen, render) menampilkan output
berjalan + penanda waktu, jadi kelihatan hidup selama menunggu.
"""
import os
import queue
import json
import subprocess
import sys
import threading
import time
import copy
import re
from datetime import datetime

import yaml

# Lingkungan VM ini punya entri proxy aneh ("[::1]") yang membuat httpx
# (dipakai gradio) gagal parse; bersihkan sebelum gradio diimpor.
for _k in ("no_proxy", "NO_PROXY"):
    if _k in os.environ:
        os.environ[_k] = ",".join(
            e for e in os.environ[_k].split(",") if "[" not in e)

from pathlib import Path  # noqa: E402

import gradio as gr  # noqa: E402

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import project_manifest  # noqa: E402


# ---------------------------------------------------------------- util
def _baca(path):
    try:
        return Path(path).read_text(encoding="utf-8")
    except OSError:
        return ""


def _stream_cmd(args):
    """Jalankan CLI project.py sebagai subprocess; yield teks output
    yang terus bertambah (dengan penanda 'masih jalan' + detik berjalan)
    supaya tombol lama tidak terasa menggantung."""
    env = dict(os.environ, PYTHONUNBUFFERED="1", PYTHONUTF8="1")
    proc = subprocess.Popen(
        [sys.executable, str(HERE / "project.py"), *[str(a) for a in args]],
        cwd=str(HERE), env=env, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True, errors="replace", bufsize=1)
    q = queue.Queue()

    def reader():
        try:
            while True:
                chunk = proc.stdout.read(1)
                if not chunk:
                    break
                q.put(chunk)
        finally:
            q.put(None)

    threading.Thread(target=reader, daemon=True).start()
    buf = ""
    mulai = time.time()
    terakhir = 0.0
    selesai = False
    while not selesai:
        try:
            chunk = q.get(timeout=1.0)
            if chunk is None:
                selesai = True
            else:
                buf += chunk
        except queue.Empty:
            pass
        kini = time.time()
        if selesai or kini - terakhir >= 1.0:
            terakhir = kini
            teks = buf.replace("\r", "\n")
            if not selesai:
                teks += f"\n... masih jalan ({int(kini - mulai)} dtk) ..."
            yield teks[-6000:]
    proc.wait()


def _run_cmd(args):
    """Jalankan perintah singkat sampai selesai, kembalikan outputnya."""
    hasil = ""
    for teks in _stream_cmd(args):
        hasil = teks
    return hasil


# ---------------------------------------------------------------- handler
def buat_baru(folder, nama):
    folder = (folder or "").strip()
    nama = (nama or "").strip()
    if not folder or not nama:
        return "Isi dulu Folder project dan Nama campaign."
    try:
        p = project_manifest.buat_template(folder, nama)
    except Exception as e:
        return f"Gagal: {e}"
    return (f"Project dibuat: {p}\nIsi project.yaml (sumber, hashtag, produk) "
            "dan brief.txt, lalu jalankan: fetch, analyze")


def impor_clippo_ui(folder, nama, url, pasted):
    """Impor ke folder, tampilkan ringkasan, dan jangan menjalankan fetch."""
    import clippo_import

    folder = (folder or "").strip()
    url = (url or "").strip()
    pasted = (pasted or "").strip()
    if not folder:
        return "Isi dulu Folder project.", "", ""
    if not url and not pasted:
        return "Isi URL campaign atau tempel HTML/teks halaman.", "", ""
    try:
        if pasted:
            raw = pasted
        else:
            raw = clippo_import.dari_url(url)
        data = clippo_import.parse_campaign_text(raw, campaign_url=url)
        if not str(data["campaign"]["nama"]).strip():
            data["campaign"]["nama"] = (nama or "").strip()
            data["nama"] = (nama or "").strip()
        if not data["campaign"]["nama"] and (nama or "").strip():
            data["campaign"]["nama"] = nama.strip()
            data["nama"] = nama.strip()
        output = clippo_import.impor_ke_folder(data, folder)
        m = project_manifest.muat_manifest(Path(folder) / "project.yaml")
        yaml_data = yaml.safe_load(
            (Path(folder) / "project.yaml").read_text(encoding="utf-8"))
        warnings = project_manifest.validasi_manifest(m, yaml_data)
    except (clippo_import.ClippoImportError, OSError, ValueError,
            yaml.YAMLError) as exc:
        return f"IMPOR CLIPPO GAGAL: {exc}", "", ""

    keras = [w for w in warnings if w["level"] == "keras"]
    for_manual = [w for w in warnings if w["kode"] == "perlu_cek_manual"]
    lines = [f"Impor selesai: {output['folder']}",
             "Belum ada fetch/unduhan bahan.",
             f"Ringkasan: {output['ringkasan']}",
             f"Validasi otomatis: {len(keras)} peringatan keras."]
    for w in keras:
        lines.append(f"PERINGATAN KERAS [{w['kode']}]: {w['pesan']}")
    for w in for_manual:
        if w not in keras:
            lines.append(f"PERINGATAN [{w['kode']}]: {w['pesan']}")
    summary = _baca(output["ringkasan"])
    yaml_text = _baca(output["project_yaml"])
    return "\n".join(lines), summary, yaml_text


_PERAN_FORM = [
    "hook", "isi", "cta", "b_roll", "testimoni", "produk_akhir",
    "footage_wajib", "poster", "logo", "qr", "brief", "surat_izin", "umum",
]
_JENIS_FORM = [
    "zodia_folder", "zodia_file", "drive_folder", "drive_file",
    "youtube", "tiktok", "instagram", "google_doc", "google_sheet",
    "file_langsung", "lokal",
]
_CARA_PAKAI_FORM = [
    "transkrip_dan_pilih_segmen", "aset_utuh", "pilih_satu",
    "dokumen", "abaikan",
]
_PERAN_LABEL = {
    "hook": "Hook",
    "isi": "Isi utama",
    "cta": "Ajakan / CTA",
    "b_roll": "B-roll",
    "testimoni": "Testimoni",
    "produk_akhir": "Produk akhir",
    "footage_wajib": "Footage wajib",
    "poster": "Poster",
    "logo": "Logo",
    "qr": "QR",
    "brief": "Brief",
    "surat_izin": "Surat izin",
    "umum": "Umum",
}
_JENIS_LABEL = {
    "zodia_folder": "Folder Zodia",
    "zodia_file": "File Zodia",
    "drive_folder": "Folder Google Drive",
    "drive_file": "File Google Drive",
    "youtube": "YouTube",
    "tiktok": "TikTok",
    "instagram": "Instagram",
    "google_doc": "Google Docs",
    "google_sheet": "Google Sheets",
    "file_langsung": "Link file langsung",
    "lokal": "File lokal",
}
_CARA_LABEL = {
    "transkrip_dan_pilih_segmen": "Transkrip dan pilih segmen",
    "aset_utuh": "Gunakan aset utuh",
    "pilih_satu": "Pilih satu",
    "dokumen": "Dokumen referensi",
    "abaikan": "Abaikan",
}


def _choice_code(value, labels):
    value = str(value or "").strip()
    if value.casefold().startswith("pilih "):
        return ""
    if value in labels:
        return value
    for code, label in labels.items():
        if value.casefold() == label.casefold():
            return code
    return value


MAX_BAHAN_FORM = 20
KOLOM_BAHAN_FORM = 10


def _ambil_form(form, *keys, default=None):
    if not isinstance(form, dict):
        return default
    for key in keys:
        if key in form and form[key] is not None:
            return form[key]
    return default


def _baris_form(value):
    if value is None:
        return []
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item).strip()]
    return [line.strip() for line in str(value).splitlines() if line.strip()]


def _social_items(value, prefix):
    if value is None:
        return []
    raw_items = value if isinstance(value, (list, tuple)) else re.split(
        r"[\s,;]+", str(value).strip(),
    )
    hasil = []
    seen = set()
    for raw in raw_items:
        token = str(raw).strip().rstrip(".,;")
        if not token:
            continue
        if not token.startswith(prefix):
            token = prefix + token.lstrip("#@")
        key = token.casefold()
        if key not in seen:
            seen.add(key)
            hasil.append(token)
    return hasil


def _angka_form(value, desimal=False):
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value) if desimal else int(value)
    try:
        from clippo_import import parse_angka_indonesia
        parsed = parse_angka_indonesia(str(value).strip())
        if parsed is None:
            return None
        return float(parsed) if desimal else int(parsed)
    except (ImportError, TypeError, ValueError, OverflowError):
        return None


def _gabung_dalam(form, current, *keys):
    value = _ambil_form(form, *keys)
    return current if value is None else value


def bangun_project_dari_form(form, existing=None):
    """Bentuk data project.yaml v2 dari form manual; field tak dikenal dipertahankan."""
    if isinstance(form, str):
        try:
            form = json.loads(form)
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON form tidak valid: {exc}") from exc
    if not isinstance(form, dict):
        raise ValueError("Form harus berupa object/mapping")
    data = copy.deepcopy(existing) if isinstance(existing, dict) else {}

    nama = str(_ambil_form(
        form, "nama_campaign", "nama", "nama_campaign_clippo",
        default=data.get("nama", ""),
    ) or "").strip()
    platform = _ambil_form(form, "platform", default=data.get("platform", ["tiktok"]))
    if isinstance(platform, str):
        platform = [x.strip() for x in re.split(r"[,\n]", platform) if x.strip()]
    elif not isinstance(platform, list):
        platform = ["tiktok"]

    campaign = copy.deepcopy(data.get("campaign") or {})
    bayaran = copy.deepcopy(campaign.get("bayaran") or {})
    durasi = copy.deepcopy(campaign.get("durasi_detik") or {})
    kualitas = copy.deepcopy(campaign.get("kualitas") or {})
    campaign.update({
        "nama": nama,
        "url": str(_ambil_form(
            form, "url_clippo", "url", "campaign_url",
            default=campaign.get("url", ""),
        ) or "").strip(),
        "brand": str(_ambil_form(
            form, "brand", default=campaign.get("brand", ""),
        ) or "").strip(),
        "platform": platform,
        "bahasa": str(_ambil_form(
            form, "bahasa", default=campaign.get("bahasa", "id"),
        ) or "id").strip(),
        "kategori": str(_ambil_form(
            form, "brand_kategori", "kategori", "brand",
            default=campaign.get("kategori", ""),
        ) or "").strip(),
        "mulai": str(_ambil_form(
            form, "tanggal_mulai", "mulai", default=campaign.get("mulai", ""),
        ) or "").strip(),
        "bayaran": bayaran,
        "durasi_detik": durasi,
        "kualitas": kualitas,
        "cta": str(_ambil_form(
            form, "cta", default=campaign.get("cta", ""),
        ) or "").strip(),
        "spark_code": str(_ambil_form(
            form, "spark_code", default=campaign.get("spark_code", ""),
        ) or "").strip(),
    })
    bayaran.update({
        "jenis": str(_ambil_form(
            form, "bayaran_jenis", "jenis_bayaran",
            default=bayaran.get("jenis", ""),
        ) or "").strip(),
        "nilai": _angka_form(_ambil_form(
            form, "bayaran_nilai", "nilai_bayaran",
            default=bayaran.get("nilai", ""),
        )),
        "klaim_maks_views": _angka_form(_ambil_form(
            form, "klaim_maks_views", "klaim_maks",
            default=bayaran.get("klaim_maks_views"),
        )),
        "sisa_budget_persen": _angka_form(_ambil_form(
            form, "sisa_budget_persen", "sisa_budget",
            default=bayaran.get("sisa_budget_persen"),
        ), desimal=True),
    })
    durasi.update({
        "min": _angka_form(_ambil_form(
            form, "durasi_min", "durasi_min_detik",
            default=durasi.get("min"),
        )),
        "maks": _angka_form(_ambil_form(
            form, "durasi_maks", "durasi_maks_detik",
            default=durasi.get("maks"),
        )),
    })
    kualitas.update({
        "resolusi_min": str(_ambil_form(
            form, "resolusi_min", default=kualitas.get("resolusi_min", ""),
        ) or "").strip(),
        "rasio": str(_ambil_form(
            form, "rasio", default=kualitas.get("rasio", ""),
        ) or "").strip(),
        "subtitle": bool(_ambil_form(
            form, "subtitle", default=kualitas.get("subtitle", False),
        )),
        "watermark_logo": bool(_ambil_form(
            form, "watermark_logo", default=kualitas.get("watermark_logo", False),
        )),
    })
    ai_editing = _ambil_form(form, "ai_editing", default=campaign.get("ai_editing", "tidak_disebut"))
    if ai_editing is not None:
        campaign["ai_editing"] = str(ai_editing).strip()
    campaign["keranjang_kuning"] = bool(_ambil_form(
        form, "keranjang_kuning", default=campaign.get("keranjang_kuning", False),
    ))
    campaign["keranjang_kuning_min_hari"] = _angka_form(_ambil_form(
        form, "keranjang_kuning_min_hari",
        default=campaign.get("keranjang_kuning_min_hari"),
    ))
    campaign["qr_wajib"] = bool(_ambil_form(
        form, "qr_wajib", default=campaign.get("qr_wajib", False),
    ))

    produk = copy.deepcopy(data.get("produk") or {})
    produk.update({
        "nama": str(_ambil_form(
            form, "produk_nama", "nama_produk",
            default=produk.get("nama", ""),
        ) or "").strip(),
        "alias": _baris_form(_ambil_form(
            form, "produk_alias", "alias_produk",
            default=produk.get("alias", []),
        )),
        "posisi": str(_ambil_form(
            form, "posisi_produk", "produk_posisi",
            default=produk.get("posisi", "bebas"),
        ) or "bebas").strip(),
        "masuk_maks_detik": _angka_form(_ambil_form(
            form, "produk_masuk_maks_detik", "masuk_maks_detik",
            default=produk.get("masuk_maks_detik"),
        )),
        "durasi_min_detik": _angka_form(_ambil_form(
            form, "produk_durasi_min", "durasi_produk_min",
            default=produk.get("durasi_min_detik"),
        )),
        "durasi_maks_detik": _angka_form(_ambil_form(
            form, "produk_durasi_maks", "durasi_produk_maks",
            default=produk.get("durasi_maks_detik"),
        )),
        "hard_selling": str(_ambil_form(
            form, "hard_selling", "produk_hard_selling",
            default=produk.get("hard_selling", "bebas"),
        ) or "bebas").strip(),
    })
    produk["wajib_tampil"] = bool(_ambil_form(
        form, "produk_wajib_tampil", default=produk.get("wajib_tampil", False),
    ))
    produk["wajib_dibahas"] = bool(_ambil_form(
        form, "produk_wajib_dibahas", default=produk.get("wajib_dibahas", False),
    ))

    hook = copy.deepcopy(data.get("hook") or {})
    hook.update({
        "maks_detik": _angka_form(_ambil_form(
            form, "hook_maks_detik", default=hook.get("maks_detik"),
        )),
        "wajib_persis": str(_ambil_form(
            form, "hook_wajib_persis", "hook_wajib",
            default=hook.get("wajib_persis", ""),
        ) or "").strip(),
        "alternatif": _baris_form(_ambil_form(
            form, "hook_alternatif", default=hook.get("alternatif", []),
        )),
    })

    aturan = copy.deepcopy(data.get("aturan") or {})
    larangan_items = _ambil_form(
        form, "larangan_kode", "larangan", "larangan_berkode",
        default=aturan.get("larangan", []),
    )
    larangan = []
    if isinstance(larangan_items, str):
        larangan_items = _baris_form(larangan_items)
    for item in larangan_items or []:
        if isinstance(item, dict):
            larangan.append(copy.deepcopy(item))
        elif str(item).strip():
            kode = str(item).strip()
            larangan.append({"kode": kode, "teks": kode, "aksi": "larangan"})
    aturan.update({
        "wajib": _baris_form(_ambil_form(
            form, "aturan_wajib", "wajib", default=aturan.get("wajib", []),
        )),
        "momen_wajib": _baris_form(_ambil_form(
            form, "momen_wajib", default=aturan.get("momen_wajib", []),
        )),
        "larangan": larangan,
        "do": _baris_form(_ambil_form(
            form, "do", "aturan_do", default=aturan.get("do", []),
        )),
        "dont": _baris_form(_ambil_form(
            form, "dont", "aturan_dont", "jangan",
            default=aturan.get("dont", []),
        )),
        "angle": str(_ambil_form(
            form, "angle_konten", default=aturan.get("angle", ""),
        ) or "").strip(),
        "key_message": str(_ambil_form(
            form, "angle_key_message", "key_message",
            default=aturan.get("key_message", ""),
        ) or "").strip(),
        "persona_catatan": str(_ambil_form(
            form, "persona_catatan", default=aturan.get("persona_catatan", ""),
        ) or "").strip(),
    })

    posting = copy.deepcopy(data.get("posting") or {})
    hashtags = _social_items(_ambil_form(
        form, "hashtags", "hashtag_wajib", default=posting.get("hashtags", []),
    ), "#")
    tags = _social_items(_ambil_form(
        form, "tags", "tag_wajib", default=posting.get("tags", []),
    ), "@")
    posting.update({
        "hashtags": hashtags,
        "tags": tags,
        "caption_wajib": str(_ambil_form(
            form, "caption_wajib", default=posting.get("caption_wajib", ""),
        ) or "").strip(),
    })

    syarat = copy.deepcopy(data.get("syarat_submit") or {})
    syarat.update({
        "min_followers": _angka_form(_ambil_form(
            form, "min_followers", default=syarat.get("min_followers"),
        )),
        "min_views": _angka_form(_ambil_form(
            form, "min_views", default=syarat.get("min_views"),
        )),
        "min_like_rate_persen": _angka_form(_ambil_form(
            form, "min_like_rate_persen", "like_rate",
            default=syarat.get("min_like_rate_persen"),
        ), desimal=True),
        "retensi_hari": _angka_form(_ambil_form(
            form, "retensi_hari", default=syarat.get("retensi_hari"),
        )),
    })

    bahan_rows = _ambil_form(form, "bahan", "bahan_video", default=None)
    if bahan_rows is not None:
        bahan = []
        for index, row in enumerate(bahan_rows or [], 1):
            if isinstance(row, dict):
                item = row
            elif isinstance(row, (list, tuple)):
                values = list(row) + [""] * 13
                item = {
                    "nama": values[0], "peran": values[1], "jenis": values[2],
                    "url": values[3], "path": values[4], "wajib": values[5],
                    "cara_pakai": values[6], "kelompok": values[7],
                    "angle": values[8], "key_message": values[9],
                    "catatan": values[10],
                }
            else:
                continue
            lokasi_url = str(item.get("url") or item.get("link") or "").strip()
            lokasi_path = str(item.get("path") or "").strip()
            if isinstance(item.get("wajib"), str):
                wajib = item["wajib"].strip().lower() in {"ya", "true", "1", "yes"}
            else:
                wajib = bool(item.get("wajib", False))
            bahan.append({
                **copy.deepcopy(item),
                "id": str(item.get("id") or f"B{index:02d}"),
                "nama": str(item.get("nama") or item.get("nama_label") or "").strip(),
                "peran": str(item.get("peran") or "umum").strip(),
                "jenis": str(item.get("jenis") or "").strip(),
                "url": lokasi_url,
                "path": lokasi_path,
                "wajib": wajib,
                "gabung": bool(item.get("gabung", True)),
                "cara_pakai": str(item.get("cara_pakai") or "aset_utuh").strip(),
                "kelompok": str(item.get("kelompok") or "").strip(),
                "subfolder": item.get("subfolder") if isinstance(item.get("subfolder"), list) else [],
                "angle": str(item.get("angle") or "").strip(),
                "key_message": str(item.get("key_message") or "").strip(),
                "timecode_penting": item.get("timecode_penting") if isinstance(item.get("timecode_penting"), list) else [],
                "perkiraan_ukuran_mb": item.get("perkiraan_ukuran_mb"),
                "catatan": str(item.get("catatan") or "").strip(),
            })
    else:
        bahan = copy.deepcopy(data.get("bahan") or [])

    manual = _baris_form(_ambil_form(
        form, "perlu_cek_manual", "cek_manual",
        default=data.get("perlu_cek_manual", []),
    ))
    manual_data = [{"teks": item} for item in manual]

    data.update({
        "versi_skema": 2,
        "nama": nama,
        "platform": platform,
        "bahasa": campaign["bahasa"],
        "campaign": campaign,
        "produk": produk,
        "hook": hook,
        "bahan": bahan,
        "aturan": aturan,
        "posting": posting,
        "syarat_submit": syarat,
        "perlu_cek_manual": manual_data,
    })
    brief = copy.deepcopy(data.get("brief") or {})
    teks_brief = _ambil_form(form, "teks_brief", "brief", "brief_campaign", default=None)
    if teks_brief is not None:
        brief["teks"] = str(teks_brief)
    brief.setdefault("file", "brief.txt")
    data["brief"] = brief

    render = copy.deepcopy(data.get("render") or {})
    if "render_caption" in form:
        render["caption"] = bool(_ambil_form(form, "render_caption", default=True))
    elif campaign.get("ai_editing") == "dilarang":
        render["caption"] = False
    data["render"] = render
    return data


def muat_project_ke_form(folder):
    """Bentuk dict form dari project.yaml v2; cocok untuk load-edit-save."""
    folder = Path(str(folder or "").strip())
    yaml_path = folder / "project.yaml"
    if not yaml_path.exists():
        raise FileNotFoundError(f"project.yaml tidak ditemukan di {folder}")
    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError("project.yaml harus berupa mapping")

    campaign = data.get("campaign") or {}
    bayaran = campaign.get("bayaran") or {}
    durasi = campaign.get("durasi_detik") or {}
    kualitas = campaign.get("kualitas") or {}
    produk = data.get("produk") or {}
    hook = data.get("hook") or {}
    aturan = data.get("aturan") or {}
    posting = data.get("posting") or {}
    syarat = data.get("syarat_submit") or {}
    brief = data.get("brief") or {}
    larangan = []
    for item in aturan.get("larangan") or []:
        if isinstance(item, dict):
            larangan.append(item.get("kode") or "")
        else:
            larangan.append(str(item))
    manual = []
    for item in data.get("perlu_cek_manual") or []:
        manual.append(item.get("teks") if isinstance(item, dict) else str(item))
    return {
        "nama_campaign": campaign.get("nama") or data.get("nama") or "",
        "url_clippo": campaign.get("url") or "",
        "brand": campaign.get("brand") or "",
        "brand_kategori": campaign.get("kategori") or "",
        "platform": campaign.get("platform") or data.get("platform") or ["tiktok"],
        "bahasa": campaign.get("bahasa") or data.get("bahasa") or "id",
        "tanggal_mulai": campaign.get("mulai") or "",
        "bayaran_jenis": bayaran.get("jenis") or "",
        "bayaran_nilai": bayaran.get("nilai") or "",
        "klaim_maks_views": bayaran.get("klaim_maks_views"),
        "sisa_budget_persen": bayaran.get("sisa_budget_persen"),
        "produk_nama": produk.get("nama") or "",
        "produk_alias": produk.get("alias") or [],
        "posisi_produk": produk.get("posisi") or "bebas",
        "produk_masuk_maks_detik": produk.get("masuk_maks_detik"),
        "produk_durasi_min": produk.get("durasi_min_detik"),
        "produk_durasi_maks": produk.get("durasi_maks_detik"),
        "hard_selling": produk.get("hard_selling") or "bebas",
        "produk_wajib_tampil": bool(produk.get("wajib_tampil")),
        "produk_wajib_dibahas": bool(produk.get("wajib_dibahas")),
        "keranjang_kuning": bool(campaign.get("keranjang_kuning")),
        "keranjang_kuning_min_hari": campaign.get("keranjang_kuning_min_hari"),
        "cta": campaign.get("cta") or "",
        "spark_code": campaign.get("spark_code") or "",
        "qr_wajib": bool(campaign.get("qr_wajib")),
        "resolusi_min": kualitas.get("resolusi_min") or "",
        "rasio": kualitas.get("rasio") or "",
        "subtitle": bool(kualitas.get("subtitle")),
        "watermark_logo": bool(kualitas.get("watermark_logo")),
        "ai_editing": campaign.get("ai_editing") or "tidak_disebut",
        "durasi_min": durasi.get("min"),
        "durasi_maks": durasi.get("maks"),
        "hook_wajib_persis": hook.get("wajib_persis") or "",
        "hook_alternatif": hook.get("alternatif") or [],
        "do": aturan.get("do") or [],
        "dont": aturan.get("dont") or [],
        "larangan_kode": larangan,
        "momen_wajib": aturan.get("momen_wajib") or [],
        "_aturan_lanjutan": {
            "angle": aturan.get("angle") or "",
            "key_message": aturan.get("key_message") or "",
            "persona_catatan": aturan.get("persona_catatan") or "",
        },
        "hashtags": posting.get("hashtags") or [],
        "tags": posting.get("tags") or [],
        "bahan": copy.deepcopy(data.get("bahan") or []),
        "min_followers": syarat.get("min_followers"),
        "min_views": syarat.get("min_views"),
        "min_like_rate_persen": syarat.get("min_like_rate_persen"),
        "retensi_hari": syarat.get("retensi_hari"),
        "perlu_cek_manual": manual,
        "teks_brief": brief.get("teks") or (
            (folder / "brief.txt").read_text(encoding="utf-8")
            if (folder / "brief.txt").exists() else ""
        ),
    }


def buat_project_dari_form(folder, form, existing=None):
    folder = Path(validasi_folder_project(folder))
    if existing is None and (folder / "project.yaml").exists():
        existing = yaml.safe_load(
            (folder / "project.yaml").read_text(encoding="utf-8"),
        ) or {}
    data = bangun_project_dari_form(form, existing)
    folder.mkdir(parents=True, exist_ok=True)
    yaml_path = folder / "project.yaml"
    brief_path = folder / "brief.txt"
    summary_path = folder / "ringkasan-clippo.md"
    yaml_path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False,
                       default_flow_style=False),
        encoding="utf-8",
    )
    brief_bebas = str(data.get("brief", {}).get("teks") or "").strip()
    brief_terstruktur = _brief_terstruktur(data)
    if brief_bebas:
        brief_text = brief_bebas + "\n\n" + brief_terstruktur
    else:
        brief_text = brief_terstruktur
    data.setdefault("brief", {})["teks"] = brief_text
    yaml_path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False,
                       default_flow_style=False),
        encoding="utf-8",
    )
    brief_path.write_text(brief_text, encoding="utf-8")
    summary_path.write_text(
        _ringkasan_project_manual(data), encoding="utf-8")
    manifest = project_manifest.muat_manifest(yaml_path)
    warnings = project_manifest.validasi_manifest(
        manifest, yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {},
    )
    keras = [w for w in warnings if w["level"] == "keras"]
    return {
        "folder": str(folder),
        "project_yaml": str(yaml_path),
        "brief": str(brief_path),
        "ringkasan": str(summary_path),
        "data": data,
        "warnings": warnings,
        "peringatan_keras": keras,
    }


bangun_project_dari_form = bangun_project_dari_form
simpan_project_dari_form = buat_project_dari_form


def _daftar_teks(items):
    if isinstance(items, str):
        items = _baris_form(items)
    return [str(item).strip() for item in (items or []) if str(item).strip()]


def _brief_terstruktur(data):
    """Susun brief dari field form agar brief.txt selalu dapat dianalisis."""
    campaign = data.get("campaign") or {}
    produk = data.get("produk") or {}
    durasi = campaign.get("durasi_detik") or {}
    hook = data.get("hook") or {}
    aturan = data.get("aturan") or {}
    posting = data.get("posting") or {}
    syarat = data.get("syarat_submit") or {}

    lines = [
        "# Brief Campaign",
        "",
        f"Campaign: {campaign.get('nama') or data.get('nama') or '(kosong)'}",
        f"Brand: {campaign.get('brand') or '(kosong)'}",
        f"Kategori: {campaign.get('kategori') or '(kosong)'}",
        f"Platform: {', '.join(campaign.get('platform') or data.get('platform') or []) or '(kosong)'}",
        f"Bahasa: {campaign.get('bahasa') or data.get('bahasa') or 'id'}",
        f"URL Clippo: {campaign.get('url') or '(kosong)'}",
        "",
        "## Produk dan durasi",
        f"Produk: {produk.get('nama') or '(kosong)'}",
        f"Alias produk: {', '.join(_daftar_teks(produk.get('alias'))) or '(kosong)'}",
        f"Posisi produk: {produk.get('posisi') or 'bebas'}",
        f"Durasi klip: {durasi.get('min') or '-'}-{durasi.get('maks') or '-'} detik",
        f"Produk masuk maksimal: {produk.get('masuk_maks_detik') or '-'} detik",
        f"Durasi tampil produk: {produk.get('durasi_min_detik') or '-'}-{produk.get('durasi_maks_detik') or '-'} detik",
        f"Hard selling: {produk.get('hard_selling') or 'bebas'}",
        f"Produk wajib tampil: {'ya' if produk.get('wajib_tampil') else 'tidak'}",
        f"Produk wajib dibahas: {'ya' if produk.get('wajib_dibahas') else 'tidak'}",
        "",
        "## Hook",
        f"Hook wajib: {hook.get('wajib_persis') or '(kosong)'}",
        f"Hook alternatif: {', '.join(_daftar_teks(hook.get('alternatif'))) or '(kosong)'}",
        "",
        "## Do dan Dont",
        f"Do: {', '.join(_daftar_teks(aturan.get('do'))) or '(kosong)'}",
        f"Dont: {', '.join(_daftar_teks(aturan.get('dont'))) or '(kosong)'}",
    ]

    larangan_kode = []
    for item in aturan.get("larangan") or []:
        kode = item.get("kode") if isinstance(item, dict) else str(item)
        if str(kode).strip():
            larangan_kode.append(str(kode).strip())
    lines.extend([
        f"Larangan berkode: {', '.join(larangan_kode) or '(kosong)'}",
        "",
        "## Momen dan angle",
        f"Momen wajib: {', '.join(_daftar_teks(aturan.get('momen_wajib'))) or '(kosong)'}",
        f"Angle: {aturan.get('angle') or '(kosong)'}",
        f"Key message: {aturan.get('key_message') or '(kosong)'}",
        f"Persona/catatan: {aturan.get('persona_catatan') or '(kosong)'}",
        "",
        "## Hashtag dan tag",
        f"Hashtag: {', '.join(_daftar_teks(posting.get('hashtags'))) or '(kosong)'}",
        f"Tag: {', '.join(_daftar_teks(posting.get('tags'))) or '(kosong)'}",
        "",
        "## Bahan",
    ])
    for index, item in enumerate(data.get("bahan") or [], 1):
        if not isinstance(item, dict):
            continue
        nama = item.get("nama") or item.get("nama_label") or "(tanpa nama)"
        peran = item.get("peran") or "umum"
        jenis = item.get("jenis") or "(jenis kosong)"
        lokasi = item.get("url") or item.get("path") or ""
        detail = f"Bahan {index}: {nama} | peran: {peran} | jenis: {jenis}"
        if lokasi:
            detail += f" | lokasi: {lokasi}"
        if item.get("wajib"):
            detail += " | wajib"
        lines.append(detail)
    if not (data.get("bahan") or []):
        lines.append("Bahan: (kosong)")

    lines.extend([
        "",
        "## Syarat submit",
        f"Minimal followers: {syarat.get('min_followers') or '-'}",
        f"Minimal views: {syarat.get('min_views') or '-'}",
        f"Like rate minimal: {syarat.get('min_like_rate_persen') or '-'}%",
        f"Retensi hari: {syarat.get('retensi_hari') or '-'}",
    ])
    return "\n".join(lines).strip() + "\n"


def sinkron_folder_project(value):
    """Satu sumber nilai untuk kedua textbox folder project."""
    return str(value or "").strip()


_sinkron_folder_project = sinkron_folder_project


def js_sinkron_folder_project():
    """Kode klien untuk menyalin textbox tanpa round-trip/race server."""
    return "(value) => value"


def validasi_folder_project(value):
    folder = sinkron_folder_project(value)
    if not folder:
        raise ValueError("Folder project wajib diisi")
    return folder


def _ringkasan_project_manual(data):
    campaign = data.get("campaign") or {}
    produk = data.get("produk") or {}
    hook = data.get("hook") or {}
    bayaran = campaign.get("bayaran") or {}
    bayaran_jenis = bayaran.get("jenis") or "(kosong)"
    bayaran_nilai = bayaran.get("nilai") or ""
    bayaran_teks = f"{bayaran_jenis} {bayaran_nilai}".rstrip()
    lines = [
        "# Ringkasan form campaign",
        "",
        f"- Nama: {campaign.get('nama') or data.get('nama') or '(kosong)'}",
        f"- Platform: {', '.join(campaign.get('platform') or []) or '(kosong)'}",
        f"- Kategori: {campaign.get('kategori') or '(kosong)'}",
        f"- URL Clippo: {campaign.get('url') or '(kosong)'}",
        f"- Bayaran: {bayaran_teks}",
        f"- Produk: {produk.get('nama') or '(kosong)'}",
        f"- Posisi produk: {produk.get('posisi') or 'bebas'}",
        f"- Hook wajib: {hook.get('wajib_persis') or '(kosong)'}",
        f"- Jumlah bahan: {len(data.get('bahan') or [])}",
        f"- Momen wajib: {len((data.get('aturan') or {}).get('momen_wajib') or [])}",
    ]
    if data.get("perlu_cek_manual"):
        lines.extend(["", "## Perlu cek manual"])
        for item in data["perlu_cek_manual"]:
            text = item.get("teks") if isinstance(item, dict) else str(item)
            lines.append(f"- {text}")
    return "\n".join(lines) + "\n"


def _baris_bahan_ui(rows, original_by_slot=None):
    bahan = []
    original_by_slot = original_by_slot or {}
    for slot, row in enumerate(rows or []):
        if not isinstance(row, (list, tuple)):
            continue
        values = list(row) + [""] * KOLOM_BAHAN_FORM
        lokasi = str(values[3] or "").strip()
        if "\n" in lokasi:
            url, path = lokasi.split("\n", 1)
            url, path = url.strip(), path.strip()
        elif lokasi.lower().startswith(("http://", "https://")):
            url, path = lokasi, ""
        else:
            url, path = "", lokasi
        wajib = values[4]
        if isinstance(wajib, str):
            wajib = wajib.strip().casefold() in {"ya", "yes", "true", "1"}
        peran = _choice_code(values[1], _PERAN_LABEL)
        jenis = _choice_code(values[2], _JENIS_LABEL)
        cara_pakai = _choice_code(values[5], _CARA_LABEL)
        nama = str(values[0] or "").strip()
        if not any((nama, peran, jenis, url, path, wajib, cara_pakai,
                    values[6], values[7], values[8], values[9])):
            continue
        item = copy.deepcopy(
            original_by_slot.get(str(slot))
            or original_by_slot.get(slot)
            or {},
        )
        item.update({
            "nama": nama,
            "peran": peran,
            "jenis": jenis,
            "url": url,
            "path": path,
            "wajib": bool(wajib),
            "cara_pakai": cara_pakai,
            "kelompok": str(values[6] or "").strip(),
            "angle": str(values[7] or "").strip(),
            "key_message": str(values[8] or "").strip(),
            "catatan": str(values[9] or "").strip(),
        })
        bahan.append(item)
    return bahan


def tambah_baris_bahan(active_slots, original_by_slot):
    active = set(active_slots or [])
    free = next(
        (index for index in range(MAX_BAHAN_FORM) if index not in active),
        None,
    )
    if free is None:
        return (
            sorted(active),
            original_by_slot or {},
            f"Batas {MAX_BAHAN_FORM} baris bahan tercapai.",
            *[gr.update(visible=index in active)
              for index in range(MAX_BAHAN_FORM)],
        )
    active.add(free)
    return (
        sorted(active),
        original_by_slot or {},
        f"Baris bahan {len(active)} ditambahkan.",
        *[gr.update(visible=index in active)
          for index in range(MAX_BAHAN_FORM)],
    )


def hapus_baris_bahan(index, active_slots, original_by_slot):
    active = set(active_slots or [])
    if index not in active:
        return (
            sorted(active),
            dict(original_by_slot or {}),
            "Baris bahan tidak aktif.",
            *[gr.update() for _ in range(KOLOM_BAHAN_FORM)],
            gr.update(visible=index in active),
        )
    if len(active) <= 1:
        return (
            sorted(active),
            dict(original_by_slot or {}),
            "Minimal 1 baris bahan harus tetap ada.",
            *[gr.update() for _ in range(KOLOM_BAHAN_FORM)],
            gr.update(visible=True),
        )
    active.discard(index)
    original_by_slot = dict(original_by_slot or {})
    original_by_slot.pop(str(index), None)
    original_by_slot.pop(index, None)
    return (
        sorted(active),
        original_by_slot,
        f"Baris bahan dihapus. Sisa {len(active)}.",
        gr.update(value=""),
        gr.update(value="Pilih peran"),
        gr.update(value="Pilih jenis link"),
        gr.update(value=""),
        gr.update(value=False),
        gr.update(value="Pilih cara pakai"),
        gr.update(value=""),
        gr.update(value=""),
        gr.update(value=""),
        gr.update(value=""),
        gr.update(visible=False),
    )


def simpan_form_terstruktur_components(*values):
    prefix_size = 45
    rows_size = MAX_BAHAN_FORM * KOLOM_BAHAN_FORM
    rows = [
        list(values[start:start + KOLOM_BAHAN_FORM])
        for start in range(prefix_size, prefix_size + rows_size,
                           KOLOM_BAHAN_FORM)
    ]
    rows = [row for row in rows if any(value not in (None, "") for value in row)]
    return kumpulkan_form_terstruktur(
        *values[:prefix_size],
        rows,
        *values[prefix_size + rows_size:],
    )


def kumpulkan_form_terstruktur(
        folder, nama_campaign, url_clippo, brand, kategori, platform,
        bahasa, tanggal_mulai, bayaran_jenis, bayaran_nilai,
        klaim_maks_views, sisa_budget_persen, produk_nama, produk_alias,
        posisi_produk, masuk_maks_detik, durasi_produk_min, durasi_produk_maks,
        hard_selling, produk_wajib_tampil, produk_wajib_dibahas,
        keranjang_kuning, keranjang_min_hari, cta, spark_code, qr_wajib,
        resolusi, rasio, subtitle, watermark, ai_editing,
        durasi_min, durasi_maks, hook_wajib, hook_alternatif, do_items,
        dont_items, larangan, teks_brief,
        momen_wajib, angle_konten, key_message, persona_catatan,
        hashtags, tags, bahan_rows, min_followers, min_views,
        like_rate, retensi_hari, perlu_cek_manual,
        original_bahan_by_slot=None):
    form = {
        "nama_campaign": nama_campaign,
        "url_clippo": url_clippo,
        "brand": brand,
        "brand_kategori": kategori,
        "kategori": kategori,
        "platform": platform or [],
        "bahasa": bahasa,
        "tanggal_mulai": tanggal_mulai,
        "bayaran_jenis": bayaran_jenis,
        "bayaran_nilai": bayaran_nilai,
        "klaim_maks_views": klaim_maks_views,
        "sisa_budget_persen": sisa_budget_persen,
        "produk_nama": produk_nama,
        "produk_alias": produk_alias,
        "posisi_produk": posisi_produk,
        "produk_masuk_maks_detik": masuk_maks_detik,
        "produk_durasi_min": durasi_produk_min,
        "produk_durasi_maks": durasi_produk_maks,
        "hard_selling": hard_selling,
        "produk_wajib_tampil": produk_wajib_tampil,
        "produk_wajib_dibahas": produk_wajib_dibahas,
        "keranjang_kuning": keranjang_kuning,
        "keranjang_kuning_min_hari": keranjang_min_hari,
        "cta": cta,
        "spark_code": spark_code,
        "qr_wajib": qr_wajib,
        "resolusi_min": resolusi,
        "rasio": rasio,
        "subtitle": subtitle,
        "watermark_logo": watermark,
        "ai_editing": ai_editing,
        "durasi_min": durasi_min,
        "durasi_maks": durasi_maks,
        "hook_wajib_persis": hook_wajib,
        "hook_alternatif": hook_alternatif,
        "do": do_items,
        "dont": dont_items,
        "larangan_kode": larangan or [],
        "teks_brief": teks_brief,
        "momen_wajib": momen_wajib,
        "angle_konten": angle_konten,
        "angle_key_message": key_message,
        "persona_catatan": persona_catatan,
        "hashtags": hashtags,
        "tags": tags,
        "bahan": _baris_bahan_ui(
            bahan_rows, original_bahan_by_slot,
        ),
        "min_followers": min_followers,
        "min_views": min_views,
        "min_like_rate_persen": like_rate,
        "retensi_hari": retensi_hari,
        "perlu_cek_manual": perlu_cek_manual,
    }
    try:
        result = buat_project_dari_form(folder, form)
        keras = result["peringatan_keras"]
        lines = [
            f"Project form dibuat: {result['folder']}",
            f"Project YAML: {result['project_yaml']}",
            f"Brief: {result['brief']}",
            f"Ringkasan: {result['ringkasan']}",
            f"Validasi otomatis: {len(keras)} peringatan keras.",
        ]
        for warning in keras:
            lines.append(
                f"PERINGATAN KERAS [{warning['kode']}]: {warning['pesan']}"
            )
        for warning in result["warnings"]:
            if warning["level"] != "keras":
                lines.append(
                    f"PERINGATAN [{warning['kode']}]: {warning['pesan']}"
                )
        return "\n".join(lines), yaml.safe_dump(
            result["data"], allow_unicode=True, sort_keys=False,
            default_flow_style=False,
        )
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return f"GAGAL MEMBUAT PROJECT DARI FORM: {exc}", ""


def muat_project_terstruktur(folder):
    try:
        form = muat_project_ke_form(folder)
        if len(form["bahan"]) > MAX_BAHAN_FORM:
            raise ValueError(
                f"Project memiliki {len(form['bahan'])} baris bahan; "
                f"form mendukung maksimum {MAX_BAHAN_FORM}. Tidak ada file yang diubah."
            )
        aturan = form.get("_aturan_lanjutan") or {}
        rows = []
        for item in form["bahan"]:
            lokasi = "\n".join(
                value for value in (item.get("url"), item.get("path"))
                if value
            )
            rows.append([
                item.get("nama") or "",
                _PERAN_LABEL.get(item.get("peran"), item.get("peran") or ""),
                _JENIS_LABEL.get(item.get("jenis"), item.get("jenis") or ""),
                lokasi,
                bool(item.get("wajib")),
                _CARA_LABEL.get(
                    item.get("cara_pakai"),
                    item.get("cara_pakai") or "",
                ),
                item.get("kelompok") or "",
                item.get("angle") or "",
                item.get("key_message") or "",
                item.get("catatan") or "",
            ])
        rows.extend([[""] * KOLOM_BAHAN_FORM] * (MAX_BAHAN_FORM - len(rows)))
        original_by_slot = {
            str(index): copy.deepcopy(item)
            for index, item in enumerate(form["bahan"])
        }
        campaign_brand = ""
        try:
            data = yaml.safe_load(
                (Path(folder) / "project.yaml").read_text(encoding="utf-8"),
            ) or {}
            campaign_brand = str((data.get("campaign") or {}).get("brand") or "")
        except (OSError, yaml.YAMLError):
            pass
        static_values = [
            form["nama_campaign"], form["url_clippo"], campaign_brand,
            form["brand_kategori"], form["platform"], form["bahasa"],
            form["tanggal_mulai"], form["bayaran_jenis"],
            form["bayaran_nilai"], form["klaim_maks_views"],
            form["sisa_budget_persen"], form["produk_nama"],
            "\n".join(form["produk_alias"]), form["posisi_produk"],
            form["produk_masuk_maks_detik"], form["produk_durasi_min"],
            form["produk_durasi_maks"], form["hard_selling"],
            form["produk_wajib_tampil"], form["produk_wajib_dibahas"],
            form.get("keranjang_kuning", False),
            form.get("keranjang_kuning_min_hari"),
            form.get("cta", ""), form.get("spark_code", ""),
            form.get("qr_wajib", False), form["resolusi_min"],
            form["rasio"], form["subtitle"], form["watermark_logo"],
            form["ai_editing"], form["durasi_min"], form["durasi_maks"],
            form["hook_wajib_persis"], "\n".join(form["hook_alternatif"]),
            "\n".join(form["do"]), "\n".join(form["dont"]),
            form["larangan_kode"], form["teks_brief"],
            "\n".join(form["momen_wajib"]), aturan.get("angle", ""),
            aturan.get("key_message", ""), aturan.get("persona_catatan", ""),
            "\n".join(form["hashtags"]), "\n".join(form["tags"]),
        ]
        trailing_values = [
            form["min_followers"], form["min_views"],
            form["min_like_rate_persen"], form["retensi_hari"],
            "\n".join(form["perlu_cek_manual"]),
        ]
        flat_rows = [value for row in rows for value in row]
        visible_row_count = max(1, len(form["bahan"]))
        return (
            f"Form dimuat dari project: {folder}",
            list(range(visible_row_count)),
            original_by_slot,
            *static_values, *flat_rows, *trailing_values,
            *[gr.update(visible=index < visible_row_count)
              for index in range(MAX_BAHAN_FORM)],
        )
    except (OSError, ValueError, yaml.YAMLError, KeyError) as exc:
        output_count = (
            2 + 44 + MAX_BAHAN_FORM * KOLOM_BAHAN_FORM + 5
            + MAX_BAHAN_FORM
        )
        return (f"Gagal memuat form: {exc}",) + (None,) * output_count


def muat_project_ke_form_ui(folder):
    """Kompatibilitas lama; UI terstruktur memakai muat_project_terstruktur."""
    try:
        form = muat_project_ke_form(folder)
        return f"Form dimuat dari project: {folder}", json.dumps(
            form, ensure_ascii=False, indent=2,
        )
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return f"Gagal memuat form: {exc}", ""


def buat_project_dari_form_ui(folder, form_json):
    try:
        result = buat_project_dari_form(folder, form_json)
        keras = result["peringatan_keras"]
        lines = [
            f"Project form dibuat: {result['folder']}",
            f"Project YAML: {result['project_yaml']}",
            f"Brief: {result['brief']}",
            f"Ringkasan: {result['ringkasan']}",
            f"Validasi otomatis: {len(keras)} peringatan keras.",
        ]
        for warning in keras:
            lines.append(
                f"PERINGATAN KERAS [{warning['kode']}]: {warning['pesan']}"
            )
        for warning in result["warnings"]:
            if warning["level"] != "keras":
                lines.append(
                    f"PERINGATAN [{warning['kode']}]: {warning['pesan']}"
                )
        return "\n".join(lines), json.dumps(
            result["data"], ensure_ascii=False, indent=2,
        )
    except (OSError, ValueError, yaml.YAMLError) as exc:
        return f"GAGAL MEMBUAT PROJECT DARI FORM: {exc}", ""


def muat(folder):
    folder = (folder or "").strip()
    if not folder:
        return "Isi dulu Folder project.", "", "", "", ""
    d = Path(folder)
    if not (d / "project.yaml").exists():
        return f"project.yaml tidak ditemukan di {folder}", "", "", "", ""
    yaml_text = _baca(d / "project.yaml")
    ringkasan = _baca(d / "ringkasan-brief.md")
    return (f"Project dimuat: {folder}",
            yaml_text,
            _baca(d / "brief.txt"), ringkasan,
            _links_from_yaml(yaml_text, "sumber"),
            _links_from_yaml(yaml_text, "aset"))


def simpan_yaml(folder, isi):
    folder = (folder or "").strip()
    if not folder:
        return "Isi dulu Folder project."
    p = Path(folder) / "project.yaml"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(isi or "", encoding="utf-8")
    return f"project.yaml disimpan: {p}"


def simpan_brief(folder, isi):
    folder = (folder or "").strip()
    if not folder:
        return "Isi dulu Folder project."
    p = Path(folder) / "brief.txt"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(isi or "", encoding="utf-8")
    return f"brief.txt disimpan: {p}"


def _links_from_yaml(isi, field):
    try:
        data = yaml.safe_load(isi) or {}
    except yaml.YAMLError:
        return ""
    if not isinstance(data, dict):
        return ""
    items = data.get(field) or []
    if not isinstance(items, list) or not items:
        return ""
    links = []
    for item in items:
        if isinstance(item, dict):
            link = item.get("url") or item.get("path") or ""
            if link:
                nama = str(item.get("nama") or "").strip()
                links.append(f"{nama} | {link}" if nama else str(link))
    return "\n".join(links)


def _parse_link_lines(text):
    entries = []
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if "|" in line:
            nama, link = line.split("|", 1)
            nama = nama.strip()
        else:
            nama, link = "", line
        link = link.strip()
        if link:
            entries.append({"nama": nama, "url": link})
    return entries


def _merge_link_entries(existing, entries, default_prefix, is_source=False):
    merged = []
    for index, entry in enumerate(entries):
        item = dict(existing[index]) if index < len(existing) else {}
        item["url"] = entry["url"]
        if entry["nama"]:
            item["nama"] = entry["nama"]
        elif not item.get("nama"):
            item["nama"] = f"{default_prefix} {index + 1}"
        if is_source:
            item.setdefault("wajib", True)
            item.setdefault("gabung", True)
        merged.append(item)
    if len(existing) > len(merged):
        merged.extend(existing[len(merged):])
    return merged


def _platforms_from_brief(brief_text):
    for line in brief_text.splitlines():
        label, separator, value = line.partition(":")
        if separator and label.strip().lower() in ("platform", "platforms"):
            normalized = value.lower()
            return [
                platform for keyword, platform in (
                    ("tiktok", "tiktok"),
                    ("instagram", "instagram"),
                    ("youtube", "youtube"),
                    ("facebook", "facebook"),
                )
                if keyword in normalized
            ]
    return []


def tambah_link_sumber(links):
    links = (links or "").rstrip()
    return f"{links}\n"


def tambah_link_aset(links):
    return tambah_link_sumber(links)


def simpan_campaign(
        folder, nama, source_urls_text, asset_urls_text, brief_text, yaml_text):
    folder = (folder or "").strip()
    nama = (nama or "").strip()
    source_entries = _parse_link_lines(source_urls_text)
    asset_entries = _parse_link_lines(asset_urls_text)
    brief_text = brief_text or ""
    yaml_text = yaml_text or ""
    if not folder:
        return "Isi dulu Folder project.", gr.skip()
    if not brief_text.strip():
        return "Tempel brief campaign dulu.", gr.skip()
    folder_path = Path(folder)
    if not yaml_text.strip() and (folder_path / "project.yaml").exists():
        try:
            yaml_text = (folder_path / "project.yaml").read_text(
                encoding="utf-8")
        except OSError as e:
            return f"Gagal membaca project.yaml: {e}", gr.skip()
    if not source_entries:
        source_entries = _parse_link_lines(
            _links_from_yaml(yaml_text, "sumber"))
    if not source_entries:
        return ("Isi link video sumber asli. Link thumbnail/pratinjau "
                "tidak bisa dipakai untuk fetch."), gr.skip()
    for kategori, entries in (
            ("sumber", source_entries), ("aset", asset_entries)):
        for index, entry in enumerate(entries, 1):
            source_url = entry["url"]
            if ("i.ytimg.com" in source_url.lower()
                    or "/_next/image" in source_url.lower()):
                return (f"Link {kategori} ke-{index} adalah thumbnail. "
                        "Salin link asli dari materi campaign."), gr.skip()

    try:
        data = yaml.safe_load(yaml_text) if yaml_text.strip() else {}
    except yaml.YAMLError as e:
        return f"project.yaml tidak valid: {e}", gr.skip()
    if data is None:
        data = {}
    if not isinstance(data, dict):
        return "Isi project.yaml harus berupa mapping YAML.", gr.skip()

    nama = nama or str(data.get("nama") or "").strip()
    if not nama:
        return "Isi Nama campaign dulu.", gr.skip()
    data["nama"] = nama

    existing_sources = data.get("sumber") or []
    if not isinstance(existing_sources, list):
        return "Bagian 'sumber' di project.yaml harus berupa daftar.", gr.skip()
    if any(not isinstance(item, dict) for item in existing_sources):
        return "Setiap sumber di project.yaml harus berupa mapping.", gr.skip()
    data["sumber"] = _merge_link_entries(
        existing_sources, source_entries, "Video", is_source=True)

    existing_assets = data.get("aset") or []
    if not isinstance(existing_assets, list):
        return "Bagian 'aset' di project.yaml harus berupa daftar.", gr.skip()
    if any(not isinstance(item, dict) for item in existing_assets):
        return "Setiap aset di project.yaml harus berupa mapping.", gr.skip()
    if not asset_entries:
        asset_entries = _parse_link_lines(_links_from_yaml(yaml_text, "aset"))
    if asset_entries:
        data["aset"] = _merge_link_entries(
            existing_assets, asset_entries, "Aset")
    else:
        data.setdefault("aset", [])
    platforms = _platforms_from_brief(brief_text)
    if platforms:
        data["platform"] = platforms
    else:
        data.setdefault("platform", ["tiktok"])
    data.setdefault("bahasa", "id")

    brief_cfg = data.get("brief") or {}
    if not isinstance(brief_cfg, dict):
        return "Bagian 'brief' di project.yaml harus berupa mapping.", gr.skip()
    brief_cfg["file"] = "brief.txt"
    brief_cfg["url"] = ""
    data["brief"] = brief_cfg
    data.setdefault("posting", {
        "hashtags": [],
        "tags": [],
        "produk": {"nama": "", "link": "", "wajib_disebut": False},
    })
    yaml_out = yaml.safe_dump(
        data, allow_unicode=True, sort_keys=False, default_flow_style=False)
    brief_path = folder_path / "brief.txt"
    yaml_path = folder_path / "project.yaml"
    try:
        folder_path.mkdir(parents=True, exist_ok=True)
        brief_path.write_text(brief_text, encoding="utf-8")
        yaml_path.write_text(yaml_out, encoding="utf-8")
    except OSError as e:
        return f"Gagal menyimpan file campaign: {e}", gr.skip()
    return (f"Berhasil disimpan:\n{brief_path}\n{yaml_path}",
            yaml_out)


def pilih_folder():
    """Buka dialog pemilih folder bawaan Windows (server jalan lokal,
    jadi dialog muncul di desktop pengguna). Kembalikan (folder, pesan)."""
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        path = filedialog.askdirectory(title="Pilih folder project")
        root.destroy()
    except Exception as e:  # tkinter tidak tersedia di mesin ini
        return (gr.skip(),
                f"Pemilih folder tidak bisa dibuka ({e}). "
                "Ketik path foldernya manual aja.",
                gr.skip())
    if not path:
        return gr.skip(), gr.skip(), gr.skip()
    normalized = path.replace("/", "\\")
    return normalized, f"Folder dipilih: {path}", normalized


def _isi_upload(berkas):
    if not berkas:
        return None
    if isinstance(berkas, (list, tuple)):
        berkas = berkas[0] if berkas else None
    path = getattr(berkas, "name", berkas)
    if not path:
        return None
    return Path(str(path)).read_text(encoding="utf-8", errors="replace")


def pakai_upload_yaml(folder, berkas):
    folder = (folder or "").strip()
    if not folder:
        return "Isi dulu Folder project.", gr.skip()
    try:
        isi = _isi_upload(berkas)
    except OSError as e:
        return f"Gagal membaca file upload: {e}", gr.skip()
    if isi is None:
        return "Pilih dulu file project.yaml-nya.", gr.skip()
    return simpan_yaml(folder, isi), isi


def pakai_upload_brief(folder, berkas):
    folder = (folder or "").strip()
    if not folder:
        return "Isi dulu Folder project.", gr.skip()
    try:
        isi = _isi_upload(berkas)
    except OSError as e:
        return f"Gagal membaca file upload: {e}", gr.skip()
    if isi is None:
        return "Pilih dulu file brief-nya.", gr.skip()
    return simpan_brief(folder, isi), isi


CONFIG_PATH = HERE / "config.yaml"


def _gemini_dari_file():
    import yaml
    try:
        data = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
        return data.get("gemini") or {}
    except Exception:
        return {}


def _status_key():
    if os.environ.get("GEMINI_API_KEY"):
        return "API key: terisi dari environment (GEMINI_API_KEY)"
    key = str(_gemini_dari_file().get("api_key") or "")
    return ("API key: sudah terisi" if key else
            "API key: belum diisi — analisa tetap jalan mode offline")


def simpan_gemini_ui(aktif, key_baru, model):
    """Simpan blok gemini: di config.yaml (blok lain tidak diubah).
    Key kosong = key lama dipertahankan."""
    import re
    import yaml
    key_baru = (key_baru or "").strip()
    model = (model or "").strip()
    lama = _gemini_dari_file()
    key = key_baru if key_baru else str(lama.get("api_key") or "")
    model_final = model or str(lama.get("model") or "gemini-flash-latest")
    blok = yaml.safe_dump(
        {"gemini": {"enabled": bool(aktif), "api_key": key,
                    "model": model_final}},
        allow_unicode=True, sort_keys=False)
    try:
        teks = (CONFIG_PATH.read_text(encoding="utf-8")
                if CONFIG_PATH.exists() else "")
        pola = re.compile(r"(?m)^gemini:\n(?:[ \t]+.*\n?)*")
        if pola.search(teks):
            teks = pola.sub(blok, teks, count=1)
        else:
            teks = teks.rstrip() + "\n\n" + blok
        CONFIG_PATH.write_text(teks, encoding="utf-8")
    except OSError as e:
        return f"Gagal menyimpan pengaturan Gemini: {e}", gr.skip(), gr.skip()
    pesan = (f"Pengaturan Gemini disimpan. Model: {model_final}. "
             f"API key: {'sudah terisi' if key else 'belum diisi'}. "
             "Langsung berlaku, tidak perlu restart UI.")
    return pesan, _status_key(), ""


def unduh_bahan(folder):
    folder = (folder or "").strip()
    if not folder:
        yield "Isi dulu Folder project."
        return
    yield from _stream_cmd(["fetch", folder])


def analisa(folder, pakai_gemini):
    folder = (folder or "").strip()
    if not folder:
        yield "Isi dulu Folder project.", ""
        return
    args = ["analyze", folder] + ([] if pakai_gemini else ["--tanpa-gemini"])
    terakhir = ""
    for teks in _stream_cmd(args):
        terakhir = teks
        yield teks, ""
    yield terakhir, _baca(Path(folder) / "ringkasan-brief.md")


def _daftar_kandidat(folder):
    import json
    p = Path(folder) / "kandidat-segmen.json"
    if not p.exists():
        return "", []
    data = json.loads(p.read_text(encoding="utf-8"))
    # Format resmi dari segment_selector: list langsung. Dict
    # {"kandidat": [...]} diterima juga untuk jaga-jaga.
    items = data.get("kandidat", []) if isinstance(data, dict) else data
    baris, pilihan = [], []
    for k in items:
        label = (f"{k['id']} — {k['file']} {k['mulai']}–{k['selesai']}s "
                 f"(skor {k['skor']})")
        baris.append(label + "\n    " + "; ".join(k.get("alasan", [])))
        pilihan.append(label)
    return "\n".join(baris), pilihan


def cari_kandidat(folder):
    folder = (folder or "").strip()
    kosong = gr.CheckboxGroup(choices=[], value=[])
    if not folder:
        yield "Isi dulu Folder project.", "", kosong, ""
        return
    terakhir = ""
    for teks in _stream_cmd(["select", folder]):
        terakhir = teks
        yield teks, "", kosong, _peringatan_kandidat_basi(folder)
    daftar, pilihan = _daftar_kandidat(folder)
    yield (terakhir, daftar, gr.CheckboxGroup(choices=pilihan, value=[]),
           _peringatan_kandidat_basi(folder))


def setujui(folder, terpilih):
    folder = (folder or "").strip()
    if not folder:
        return "Isi dulu Folder project."
    ids = [str(t).split(" ")[0] for t in (terpilih or [])]
    if not ids:
        return "Centang dulu segmen yang disetujui."
    return _run_cmd(["approve", folder, ",".join(ids)])


def render_klip(folder, mode_caption):
    folder = (folder or "").strip()
    if not folder:
        yield "Isi dulu Folder project."
        return
    args = ["build", folder]
    if mode_caption == "Nyala":
        args.append("--caption")
    elif mode_caption == "Mati":
        args.append("--tanpa-caption")
    yield from _stream_cmd(args)


def ekspor_potongan(folder):
    folder = (folder or "").strip()
    if not folder:
        yield "Isi dulu Folder project."
        return
    yield from _stream_cmd(["export-pieces", folder])


def cek_kepatuhan(folder):
    folder = (folder or "").strip()
    if not folder:
        yield "Isi dulu Folder project.", ""
        return
    terakhir = ""
    for teks in _stream_cmd(["check", folder]):
        terakhir = teks
        yield teks, ""
    yield terakhir, _baca(Path(folder) / "laporan-kepatuhan.md")


def buat_paket(folder):
    folder = (folder or "").strip()
    if not folder:
        yield "Isi dulu Folder project."
        return
    yield from _stream_cmd(["pack", folder])


def buat_panduan(folder):
    folder = (folder or "").strip()
    if not folder:
        yield "Isi dulu Folder project.", ""
        return
    terakhir = ""
    for teks in _stream_cmd(["guide", folder]):
        terakhir = teks
        yield teks, ""
    yield terakhir, _baca(Path(folder) / "output" / "panduan-edit.md")


def daftar_bahan_transkrip(folder):
    folder = (folder or "").strip()
    if not folder:
        return []
    import segment_selector
    return [video.name for video in segment_selector.daftar_bahan(Path(folder))]


def _update_dropdown_transkrip(folder):
    pilihan = daftar_bahan_transkrip(folder)
    return gr.Dropdown(choices=pilihan, value=pilihan[0] if pilihan else None)


def transkrip_bahan(folder):
    folder = (folder or "").strip()
    if not folder:
        yield "Isi dulu Folder project.", gr.Dropdown(choices=[], value=None)
        return
    terakhir = ""
    for teks in _stream_cmd(["transcribe", folder]):
        terakhir = teks
        yield teks, _update_dropdown_transkrip(folder)
    yield terakhir, _update_dropdown_transkrip(folder)


def kandidat_transkrip_basi(folder):
    folder = Path(folder)
    kandidat = folder / "kandidat-segmen.json"
    if not kandidat.exists():
        return False
    marker = folder / ".kandidat-transkrip-basi"
    if marker.exists():
        return True
    waktu_kandidat = kandidat.stat().st_mtime_ns
    cache_dir = folder / "transkrip"
    return cache_dir.exists() and any(
        p.stat().st_mtime_ns > waktu_kandidat
        for p in cache_dir.glob("*.json")
    )


def _peringatan_kandidat_basi(folder):
    if kandidat_transkrip_basi(folder):
        return ("⚠️ Kandidat segmen sudah basi karena cache transkrip berubah. "
                "Jalankan **Cari Kandidat Segmen (select)** lagi. File "
                "`kandidat-segmen.json` lama tetap disimpan.")
    return ""


def _format_transkrip_editor(segs):
    tabel = [
        [f"{float(seg['start']):.2f}", f"{float(seg['end']):.2f}",
         str(seg.get("text", ""))]
        for seg in segs
    ]
    import dictionary_manager
    kamus = dictionary_manager.load_dictionary()
    unknown_per_segmen = []
    for seg in segs:
        unknown = dictionary_manager.find_unknown_words(
            [seg], kamus, min_frequency=1)
        if unknown:
            waktu = float(seg["start"])
            daftar = ", ".join(sorted(unknown))
            unknown_per_segmen.append(f"- {waktu:.2f}s: {daftar}")
    if unknown_per_segmen:
        saran = ("Kata tidak dikenal (saran saja, bukan koreksi otomatis):\n"
                 + "\n".join(unknown_per_segmen))
    else:
        saran = "Tidak ada kata tidak dikenal yang terdeteksi."
    return tabel, saran


def muat_editor_transkrip(folder, nama_video):
    folder = (folder or "").strip()
    nama_video = (nama_video or "").strip()
    if not folder or not nama_video:
        return "Pilih folder project dan bahan video.", [], "", ""
    import segment_selector
    videos = {video.name: video
              for video in segment_selector.daftar_bahan(Path(folder))}
    video = videos.get(nama_video)
    if video is None:
        return "Bahan video tidak ditemukan. Perbarui pilihan bahan.", [], "", ""
    cache = Path(folder) / "transkrip" / f"{video.stem}.json"
    if not cache.exists():
        return ("Cache transkrip belum ada. Jalankan Transkrip Bahan dulu.",
                [], "", _peringatan_kandidat_basi(folder))
    segs = json.loads(cache.read_text(encoding="utf-8-sig"))
    tabel, saran = _format_transkrip_editor(segs)
    return (f"{len(segs)} segmen dimuat dari {cache}. "
            "Edit kolom Teks, lalu simpan.", tabel, saran,
            _peringatan_kandidat_basi(folder))


def _rows_from_editor(rows):
    if rows is None:
        return []
    if hasattr(rows, "tolist"):
        rows = rows.tolist()
    elif hasattr(rows, "values"):
        rows = rows.values.tolist()
    if isinstance(rows, dict):
        rows = rows.get("data", [])
    return rows


def _transkrip_dari_editor(folder, nama_video, rows):
    import segment_selector
    videos = {video.name: video
              for video in segment_selector.daftar_bahan(Path(folder))}
    video = videos.get((nama_video or "").strip())
    if video is None:
        raise ValueError("Pilih bahan video yang tersedia.")
    cache = Path(folder) / "transkrip" / f"{video.stem}.json"
    if not cache.exists():
        raise FileNotFoundError(f"Cache transkrip tidak ditemukan: {cache}")
    segs = json.loads(cache.read_text(encoding="utf-8-sig"))
    rows = _rows_from_editor(rows)
    if len(rows) != len(segs):
        raise ValueError(
            "Jumlah baris editor berubah. Muat ulang transkrip sebelum "
            "menyimpan agar timestamp segmen tetap cocok.")
    hasil = []
    for seg, row in zip(segs, rows):
        if not isinstance(row, (list, tuple)) or len(row) < 3:
            raise ValueError("Format tabel transkrip tidak valid.")
        baru = dict(seg)
        teks = str(row[2] if row[2] is not None else "")
        baru["text"] = teks
        if teks != str(seg.get("text", "")):
            segment_selector.perbarui_kata_segmen(baru, teks)
        hasil.append(baru)
    return cache, segs, hasil


def _simpan_transkrip(folder, video_name, rows):
    folder = Path((folder or "").strip())
    cache, sebelumnya, segs = _transkrip_dari_editor(
        folder, video_name, rows)
    berubah = segs != sebelumnya
    perlu_tulis = berubah or cache.read_bytes().startswith(b"\xef\xbb\xbf")
    if perlu_tulis:
        cache.write_text(json.dumps(segs, indent=2, ensure_ascii=False),
                         encoding="utf-8")
        kandidat = folder / "kandidat-segmen.json"
        if kandidat.exists():
            marker = folder / ".kandidat-transkrip-basi"
            marker.write_text("Cache transkrip diedit.\n", encoding="utf-8")
        log_path = folder / "transkrip-edit.log"
        with log_path.open("a", encoding="utf-8") as log:
            log.write(
                f"[{datetime.now().isoformat(timespec='seconds')}] "
                f"Transkrip {video_name} diedit; jalankan ulang select. "
                f"Kandidat lama tidak dihapus.\n")
    tabel, saran = _format_transkrip_editor(segs)
    if berubah:
        status = f"Perubahan transkrip {video_name} disimpan ke {cache}."
    elif perlu_tulis:
        status = f"Cache transkrip {video_name} disimpan tanpa BOM ke {cache}."
    else:
        status = "Tidak ada perubahan teks untuk disimpan."
    if perlu_tulis:
        status += (" Kandidat lama tetap disimpan; jalankan ulang select. "
                   f"Log: {folder / 'transkrip-edit.log'}")
    return status, tabel, saran, _peringatan_kandidat_basi(folder)


def simpan_editor_transkrip(folder, nama_video, rows):
    folder = (folder or "").strip()
    if not folder:
        return "Isi dulu Folder project.", [], "", ""
    try:
        return _simpan_transkrip(folder, nama_video, rows)
    except (OSError, ValueError, json.JSONDecodeError) as e:
        return f"Gagal menyimpan transkrip: {e}", rows, "", \
            _peringatan_kandidat_basi(folder)


def ganti_transkrip_global(folder, nama_video, rows, cari, ganti):
    folder = (folder or "").strip()
    if not folder:
        return "Isi dulu Folder project.", [], "", ""
    try:
        import segment_selector
        _, _, segs = _transkrip_dari_editor(folder, nama_video, rows)
        segs, count = segment_selector.ganti_teks_transkrip(
            segs, str(cari or ""), str(ganti or ""))
        if count == 0:
            status, tabel, saran, warning = _simpan_transkrip(
                folder, nama_video, rows)
            return (f"Teks '{cari}' tidak ditemukan. {status}",
                    tabel, saran, warning)
        tabel_awal, _ = _format_transkrip_editor(segs)
        rows_baru = [
            [row[0], row[1], seg["text"]]
            for row, seg in zip(tabel_awal, segs)
        ]
        status, tabel, saran, warning = _simpan_transkrip(
            folder, nama_video, rows_baru)
        return (f"{count} penggantian disimpan. {status}",
                tabel, saran, warning)
    except (OSError, ValueError, json.JSONDecodeError) as e:
        return f"Gagal mengganti teks transkrip: {e}", rows, "", \
            _peringatan_kandidat_basi(folder)


# ---------------------------------------------------------------- UI
def build_ui():
    with gr.Blocks(title="Clip-Pro — Mode Project Clippo") as demo:
        gr.Markdown("# Clip-Pro — Mode Project Clippo\n"
                    "Satu project campaign = banyak bahan + satu brief. "
                    "Kerjakan dari atas ke bawah.")
        with gr.Row():
            folder = gr.Textbox(label="Folder project",
                                placeholder="mis. projects/protabumin")
            btn_pilih = gr.Button("Pilih Folder…")
            nama = gr.Textbox(label="Nama campaign (untuk project baru)")
        with gr.Row():
            btn_baru = gr.Button("Buat Project Baru")
            btn_muat = gr.Button("Muat Project")
        status = gr.Textbox(label="Hasil / pesan", lines=4)

        with gr.Accordion("Impor campaign dari Clippo", open=True):
            clippo_url = gr.Textbox(
                label="URL campaign Clippo",
                placeholder="https://app.clippo.id/campaigns/<id>")
            clippo_paste = gr.Textbox(
                label="HTML/teks halaman (fallback login-gated)",
                placeholder="Tempel HTML atau teks campaign bila login diperlukan",
                lines=8)
            btn_import_clippo = gr.Button(
                "Impor dari Clippo", variant="primary")
            clippo_summary = gr.Textbox(
                label="Ringkasan untuk diperiksa",
                lines=14)

        with gr.Accordion(
                "Form manual campaign — Deskripsi, Brief, Angle, Bahan",
                open=False):
            gr.Markdown(
                "Isi manual tanpa fetch. Bagian ini memuat dan menyimpan "
                "project.yaml v2; `Muat project.yaml` mengisi seluruh field "
                "yang tersedia dan menyimpan ulang tanpa menghapus field lain.")
            with gr.Accordion("Deskripsi", open=True):
                with gr.Row():
                    form_nama = gr.Textbox(label="Nama campaign")
                    form_url = gr.Textbox(label="URL Clippo")
                form_platform = gr.CheckboxGroup(
                    label="Platform",
                    choices=["tiktok", "instagram", "facebook",
                             "threads", "youtube"],
                    value=["tiktok"],
                )
                with gr.Row():
                    form_produk_nama = gr.Textbox(label="Nama produk")
                form_produk_posisi = gr.Radio(
                    label="Posisi produk",
                    choices=["awal", "akhir", "bebas"],
                    value="bebas",
                )
                with gr.Row():
                    form_produk_durasi_min = gr.Number(
                        label="Durasi produk min (detik)", precision=0)
                    form_produk_durasi_maks = gr.Number(
                        label="Durasi produk maks (detik)", precision=0)
                with gr.Row():
                    form_produk_masuk = gr.Number(
                        label="Produk masuk maks detik", precision=0)
                form_hard_selling = gr.Radio(
                    label="Hard selling",
                    choices=["wajib", "dilarang", "bebas"],
                    value="bebas",
                )
                with gr.Row():
                    form_keranjang = gr.Checkbox(label="Keranjang kuning")
                form_ai_editing = gr.Radio(
                    label="AI editing",
                    choices=["dilarang", "boleh"],
                    value="boleh",
                )

            with gr.Accordion("Panduan Campaign", open=False):
                gr.Markdown(
                    "Isi panduan visual dan operasional campaign pada field "
                    "Brief Campaign serta bagian Angle Konten.")

            with gr.Accordion("Brief Campaign", open=True):
                with gr.Row():
                    form_durasi_min = gr.Number(
                        label="Durasi min detik", precision=0)
                    form_durasi_maks = gr.Number(
                        label="Durasi maks detik", precision=0)
                form_hook_wajib = gr.Textbox(
                    label="Hook wajib persis", lines=2)
                form_hook_alt = gr.Textbox(
                    label="Hook alternatif (satu per baris)", lines=4)
                with gr.Row():
                    form_do = gr.Textbox(
                        label="Do (satu per baris)", lines=5)
                    form_dont = gr.Textbox(
                        label="Dont (satu per baris)", lines=5)
                form_larangan = gr.CheckboxGroup(
                    label="Larangan berkode",
                    choices=sorted(project_manifest.KODE_LARANGAN_Dikenal),
                )

            with gr.Accordion("Angle Konten", open=True):
                form_momen = gr.Textbox(
                    label="Momen wajib (satu per baris)", lines=7)

            with gr.Accordion("Sumber dan Bahan Video", open=True):
                gr.Markdown(
                    "Hashtag/tag dapat dipisahkan dengan baris baru, spasi, "
                    "atau koma; tanda # dan @ akan dipertahankan. Contoh: "
                    "`#Ozzaskin #Sunscreen, #Skincare`.")
                with gr.Row():
                    form_hashtags = gr.Textbox(
                        label="Hashtag wajib (baris, spasi, atau koma)",
                        lines=4,
                        placeholder="#Ozzaskin #Skincare, #Sunscreen")
                    form_tags = gr.Textbox(
                        label="Tag wajib (baris, spasi, atau koma)",
                        lines=4,
                        placeholder="@creator1 @creator2")
                gr.Markdown(
                    "Contoh bahan: **Footage produk | Footage wajib | "
                    "Folder Zodia | https://...**. Setiap baris berisi label, "
                    "peran, jenis link, URL/path, dan checkbox Wajib. Klik "
                    "Tambah baris bahan untuk menambah bahan. Detail cara "
                    "pakai dan catatan tersedia per baris.")
                form_bahan_slots = gr.State([0])
                form_bahan_original = gr.State({})
                form_bahan_rows = []
                form_bahan_row_containers = []
                for row_index in range(MAX_BAHAN_FORM):
                    with gr.Column(visible=(row_index == 0)) as row_container:
                        with gr.Row():
                            label = gr.Textbox(
                                label="Label", scale=2,
                                placeholder="Footage produk")
                            peran = gr.Dropdown(
                                label="Peran",
                                choices=["Pilih peran", *list(_PERAN_LABEL.values())],
                                value="Pilih peran",
                                allow_custom_value=True,
                            )
                            jenis = gr.Dropdown(
                                label="Jenis link",
                                choices=["Pilih jenis link", *list(_JENIS_LABEL.values())],
                                value="Pilih jenis link",
                                allow_custom_value=True,
                            )
                            lokasi = gr.Textbox(
                                label="URL/path", scale=2,
                                placeholder="https://... atau /path/file")
                            wajib = gr.Checkbox(label="Wajib")
                            hapus = gr.Button("Hapus baris", size="sm")
                        with gr.Accordion("Detail bahan (opsional)", open=False):
                            with gr.Row():
                                cara = gr.Dropdown(
                                    label="Cara pakai",
                                    choices=[
                                        "Pilih cara pakai",
                                        *list(_CARA_LABEL.values()),
                                    ],
                                    value="Pilih cara pakai",
                                    allow_custom_value=True,
                                )
                                kelompok = gr.Textbox(label="Kelompok")
                                angle_bahan = gr.Textbox(label="Angle")
                            with gr.Row():
                                key_message_bahan = gr.Textbox(
                                    label="Key message")
                                catatan = gr.Textbox(label="Catatan")
                    form_bahan_rows.append({
                        "container": row_container,
                        "fields": [
                            label, peran, jenis, lokasi, wajib, cara,
                            kelompok, angle_bahan, key_message_bahan, catatan,
                        ],
                        "delete": hapus,
                    })
                with gr.Row():
                    btn_tambah_bahan = gr.Button(
                        "+ Tambah baris bahan", variant="secondary")
                    form_bahan_status = gr.Textbox(
                        label="Status baris bahan", interactive=False)

            with gr.Accordion("Syarat Submit", open=True):
                with gr.Row():
                    form_min_followers = gr.Number(
                        label="Minimal followers", precision=0)
                    form_min_views = gr.Textbox(label="Minimal views")
                    form_like_rate = gr.Textbox(label="Like rate (%)")
                    form_retensi = gr.Number(
                        label="Retensi hari", precision=0)

            with gr.Accordion("Lanjutan (opsional)", open=False):
                gr.Markdown(
                    "Field jarang dipakai tetap dapat diedit. Field yang "
                    "tidak diubah dari project.yaml akan tetap dipertahankan.")
                with gr.Accordion("Campaign", open=False):
                    with gr.Row():
                        form_brand = gr.Textbox(label="Brand")
                        form_kategori = gr.Textbox(label="Kategori")
                    with gr.Row():
                        form_bahasa = gr.Textbox(label="Bahasa", value="id")
                        form_tanggal = gr.Textbox(label="Tanggal mulai")
                    with gr.Row():
                        form_bayar_jenis = gr.Dropdown(
                            label="Jenis bayaran",
                            choices=["", "cpm", "per_video"],
                            value="",
                        )
                        form_bayar_nilai = gr.Textbox(label="Nilai bayaran")
                        form_klaim = gr.Textbox(label="Klaim maks views")
                        form_budget = gr.Textbox(label="Sisa budget (%)")
                    form_keranjang_min = gr.Number(
                        label="Keranjang kuning min hari", precision=0)
                    with gr.Row():
                        form_cta = gr.Textbox(label="CTA")
                        form_spark = gr.Textbox(label="Spark code")
                    with gr.Row():
                        form_qr = gr.Checkbox(label="QR wajib")
                        form_resolusi = gr.Textbox(label="Resolusi minimum")
                        form_rasio = gr.Textbox(label="Rasio")
                    with gr.Row():
                        form_subtitle = gr.Checkbox(label="Subtitle")
                        form_watermark = gr.Checkbox(label="Watermark logo")
                with gr.Accordion("Produk", open=False):
                    form_produk_alias = gr.Textbox(
                        label="Alias produk (satu per baris)", lines=3)
                    with gr.Row():
                        form_produk_wajib_tampil = gr.Checkbox(
                            label="Produk wajib tampil")
                        form_produk_wajib_bahas = gr.Checkbox(
                            label="Produk wajib dibahas")
                with gr.Accordion("Brief dan angle", open=False):
                    form_brief_teks = gr.Textbox(
                        label="Teks brief bebas", lines=7)
                    with gr.Row():
                        form_angle = gr.Textbox(
                            label="Angle/key message", lines=3)
                        form_key_message = gr.Textbox(
                            label="Key message angle", lines=3)
                        form_persona = gr.Textbox(
                            label="Persona/catatan angle", lines=3)
                form_manual = gr.Textbox(
                    label="Perlu cek manual (satu per baris)", lines=4)

            gr.Markdown(
                "Pilih folder tujuan sebelum membuat project. Folder wajib "
                "diisi; contoh `projects/ozzaskin`. Nilai ini tersinkron "
                "dengan Folder project di bagian atas.")
            form_folder = gr.Textbox(
                label="Folder project tujuan (wajib)",
                placeholder="projects/nama-campaign",
            )
            with gr.Row():
                btn_load_form = gr.Button("Muat project.yaml ke form")
                btn_save_form = gr.Button(
                    "Buat Project dari Form", variant="primary")
            form_summary = gr.Textbox(
                label="Hasil form manual + validasi",
                lines=12,
            )

        with gr.Accordion("1. Isi project.yaml dan brief.txt", open=True):
            gr.Markdown(
                "Sumber video adalah video yang akan dipotong. Aset campaign "
                "seperti footage produk atau hook dipisahkan supaya tidak "
                "ikut diproses sebagai video utama. Sumber dapat berupa "
                "URL, path file lokal, atau folder Google Drive/Nextcloud; "
                "isi folder dan subfolder diunduh ke kategori yang dipilih. "
                "Isi satu per baris, boleh "
                "pakai format **Nama | URL/path**.")
            source_url_box = gr.Textbox(
                label="Sumber video (satu link per baris)",
                placeholder="URL video, link folder Drive/Nextcloud, atau path lokal",
                lines=2)
            btn_add_source = gr.Button("+ Tambah sumber video")
            asset_url_box = gr.Textbox(
                label="Aset campaign (footage produk, hook, dll.)",
                placeholder="Contoh: Footage produk | https://...",
                lines=2)
            btn_add_asset = gr.Button("+ Tambah aset")
            brief_box = gr.Textbox(label="brief.txt", lines=14)
            btn_campaign = gr.Button("Simpan Brief + Sumber", variant="primary")
            yaml_box = gr.Textbox(label="project.yaml", lines=14)
            btn_yaml = gr.Button("Simpan project.yaml")
            up_yaml = gr.File(label="Upload file project.yaml",
                              file_count="single", type="filepath",
                              file_types=[".yaml", ".yml", ".txt"])
            btn_up_yaml = gr.Button("Pakai file upload untuk project.yaml")
            btn_brief = gr.Button("Simpan brief.txt")
            up_brief = gr.File(label="Upload file brief (.txt)",
                               file_count="single", type="filepath",
                               file_types=[".txt", ".md"])
            btn_up_brief = gr.Button("Pakai file upload untuk brief.txt")

        _g0 = _gemini_dari_file()
        with gr.Accordion("Pengaturan Gemini (API key & model)", open=False):
            g_aktif = gr.Checkbox(label="Gemini aktif",
                                  value=bool(_g0.get("enabled", True)))
            g_key = gr.Textbox(
                label="API key Gemini (kosongkan bila tidak diubah)",
                type="password",
                placeholder="paste API key Gemini di sini")
            g_key_status = gr.Textbox(label="Status API key",
                                      interactive=False, value=_status_key())
            g_model = gr.Textbox(
                label="Model Gemini",
                value=str(_g0.get("model") or "gemini-flash-latest"))
            btn_gemini = gr.Button("Simpan Pengaturan Gemini")

        gr.Markdown("## 2. Bahan dan brief")
        with gr.Row():
            btn_fetch = gr.Button("Unduh Bahan (fetch)")
            cb_gemini = gr.Checkbox(
                label="Perkaya analisa pakai Gemini (bila API key diatur)",
                value=True)
            btn_analyze = gr.Button("Analisa Brief (analyze)")
        ringkasan = gr.Textbox(label="Ringkasan brief", lines=10)

        gr.Markdown("## 2a. Transkrip dan validasi bahan")
        gr.Markdown(
            "Transkripkan bahan satu kali, periksa nama/istilah, lalu edit "
            "teks segmen sebelum memilih kandidat. Cache yang sudah ada "
            "tidak ditranskrip ulang. Kolom timestamp hanya referensi; "
            "perubahan teks akan menyelaraskan ulang kata tanpa menghapus "
            "waktunya.")
        btn_transcribe = gr.Button("Transkrip Bahan (transcribe)")
        transcript_video = gr.Dropdown(
            label="Bahan video", choices=[], value=None)
        btn_load_transcript = gr.Button("Muat Transkrip")
        transcript_table = gr.Dataframe(
            headers=["Mulai (s)", "Selesai (s)", "Teks"],
            datatype=["str", "str", "str"], type="array",
            interactive=True, row_count=(1, "dynamic"),
            label="Segmen transkrip")
        unknown_words = gr.Markdown()
        with gr.Row():
            find_text = gr.Textbox(label="Cari", placeholder="protobomin")
            replace_text = gr.Textbox(label="Ganti", placeholder="protabumin")
            btn_replace = gr.Button("Ganti di semua segmen + kata")
        with gr.Row():
            btn_save_transcript = gr.Button("Simpan Edit Transkrip",
                                            variant="primary")
            transcript_stale_warning = gr.Markdown()

        gr.Markdown("## 3. Pilih segmen")
        btn_select = gr.Button("Cari Kandidat Segmen (select)")
        daftar = gr.Textbox(label="Daftar kandidat + alasan skor", lines=10)
        candidate_stale_warning = gr.Markdown()
        centang = gr.CheckboxGroup(label="Centang segmen yang disetujui",
                                   choices=[])
        btn_approve = gr.Button("Setujui Pilihan (approve)")

        gr.Markdown("## 4. Hasilkan klip")
        mode_caption = gr.Radio(
            ["Ikuti pengaturan project", "Nyala", "Mati"],
            value="Ikuti pengaturan project",
            label="Caption klip (matikan bila bahan sudah ada caption bakar)")
        with gr.Row():
            btn_build = gr.Button("Render Klip (build)")
            btn_export_pieces = gr.Button("Ekspor Potongan")
            btn_guide = gr.Button("Buat Panduan CapCut (guide)")

        gr.Markdown("## 5. Cek dan kemas")
        with gr.Row():
            btn_check = gr.Button("Cek Kepatuhan (check)")
            btn_pack = gr.Button("Buat Paket Pengajuan (pack)")
        laporan = gr.Textbox(label="Laporan kepatuhan / panduan edit",
                             lines=12)

        btn_pilih.click(pilih_folder, [], [folder, status, form_folder])
        btn_up_yaml.click(pakai_upload_yaml, [folder, up_yaml],
                          [status, yaml_box])
        btn_up_brief.click(pakai_upload_brief, [folder, up_brief],
                           [status, brief_box])
        btn_baru.click(buat_baru, [folder, nama], [status])
        btn_muat.click(muat, [folder],
                       [status, yaml_box, brief_box, ringkasan,
                        source_url_box, asset_url_box])
        btn_import_clippo.click(
            impor_clippo_ui,
            [folder, nama, clippo_url, clippo_paste],
            [status, clippo_summary, yaml_box],
            queue=False)
        form_static_components = [
            form_nama, form_url, form_brand, form_kategori,
            form_platform, form_bahasa, form_tanggal,
            form_bayar_jenis, form_bayar_nilai, form_klaim, form_budget,
            form_produk_nama, form_produk_alias, form_produk_posisi,
            form_produk_masuk, form_produk_durasi_min,
            form_produk_durasi_maks, form_hard_selling,
            form_produk_wajib_tampil, form_produk_wajib_bahas,
            form_keranjang, form_keranjang_min, form_cta, form_spark,
            form_qr, form_resolusi, form_rasio, form_subtitle,
            form_watermark, form_ai_editing,
            form_durasi_min, form_durasi_maks,
            form_hook_wajib, form_hook_alt, form_do, form_dont,
            form_larangan, form_brief_teks,
            form_momen, form_angle, form_key_message, form_persona,
            form_hashtags, form_tags,
        ]
        form_bahan_components = [
            component
            for row in form_bahan_rows
            for component in row["fields"]
        ]
        form_trailing_components = [
            form_min_followers, form_min_views, form_like_rate,
            form_retensi, form_manual,
        ]
        form_load_outputs = [
            form_summary, form_bahan_slots, form_bahan_original,
            *form_static_components,
            *form_bahan_components, *form_trailing_components,
            *[row["container"] for row in form_bahan_rows],
        ]
        btn_load_form.click(
            muat_project_terstruktur,
            [folder],
            form_load_outputs,
            queue=False)
        form_save_inputs = [
            form_folder,
            *form_static_components,
            *form_bahan_components,
            *form_trailing_components,
            form_bahan_original,
        ]
        btn_save_form.click(
            simpan_form_terstruktur_components,
            form_save_inputs,
            [form_summary, yaml_box],
            queue=False)
        # Sinkronisasi langsung di browser: tidak ada permintaan server lama
        # yang dapat menimpa nilai ketikan terbaru.
        folder.input(
            fn=None,
            inputs=[folder],
            outputs=[form_folder],
            js=js_sinkron_folder_project(),
            queue=False,
        )
        form_folder.input(
            fn=None,
            inputs=[form_folder],
            outputs=[folder],
            js=js_sinkron_folder_project(),
            queue=False,
        )
        form_bahan_visibility = [
            row["container"] for row in form_bahan_rows
        ]
        btn_tambah_bahan.click(
            tambah_baris_bahan,
            [form_bahan_slots, form_bahan_original],
            [form_bahan_slots, form_bahan_original, form_bahan_status,
             *form_bahan_visibility],
            queue=False,
        )
        for row_index, row in enumerate(form_bahan_rows):
            row["delete"].click(
                lambda active, original, index=row_index:
                    hapus_baris_bahan(index, active, original),
                [form_bahan_slots, form_bahan_original],
                [form_bahan_slots, form_bahan_original, form_bahan_status,
                 *row["fields"], row["container"]],
                queue=False,
            )
        btn_add_source.click(
            tambah_link_sumber, [source_url_box], [source_url_box],
            queue=False)
        btn_add_asset.click(
            tambah_link_aset, [asset_url_box], [asset_url_box],
            queue=False)
        btn_campaign.click(
            simpan_campaign,
            [folder, nama, source_url_box, asset_url_box, brief_box, yaml_box],
            [status, yaml_box], queue=False)
        btn_yaml.click(simpan_yaml, [folder, yaml_box], [status])
        btn_brief.click(simpan_brief, [folder, brief_box], [status])
        btn_gemini.click(simpan_gemini_ui, [g_aktif, g_key, g_model],
                         [status, g_key_status, g_key])
        btn_fetch.click(unduh_bahan, [folder], [status])
        btn_analyze.click(analisa, [folder, cb_gemini], [status, ringkasan])
        folder.change(_update_dropdown_transkrip, [folder], [transcript_video])
        btn_transcribe.click(
            transkrip_bahan, [folder], [status, transcript_video])
        btn_load_transcript.click(
            muat_editor_transkrip, [folder, transcript_video],
            [status, transcript_table, unknown_words,
             transcript_stale_warning])
        transcript_video.change(
            muat_editor_transkrip, [folder, transcript_video],
            [status, transcript_table, unknown_words,
             transcript_stale_warning])
        btn_save_transcript.click(
            simpan_editor_transkrip,
            [folder, transcript_video, transcript_table],
            [status, transcript_table, unknown_words,
             transcript_stale_warning])
        btn_replace.click(
            ganti_transkrip_global,
            [folder, transcript_video, transcript_table, find_text,
             replace_text],
            [status, transcript_table, unknown_words,
             transcript_stale_warning])
        btn_select.click(
            cari_kandidat, [folder],
            [status, daftar, centang, candidate_stale_warning])
        btn_approve.click(setujui, [folder, centang], [status])
        btn_build.click(render_klip, [folder, mode_caption], [status])
        btn_export_pieces.click(
            ekspor_potongan, [folder], [status])
        btn_guide.click(buat_panduan, [folder], [status, laporan])
        btn_check.click(cek_kepatuhan, [folder], [status, laporan])
        btn_pack.click(buat_paket, [folder], [status])
    return demo


if __name__ == "__main__":
    build_ui().queue().launch(
        server_name="127.0.0.1", server_port=7860, inbrowser=True)
