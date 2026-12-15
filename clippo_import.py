"""Importer halaman campaign Clippo ke manifest project.yaml v2."""

from __future__ import annotations

import html
import os
import re
import sys
from pathlib import Path
from typing import Iterable
from urllib.parse import urlparse

import requests
import yaml


PERAN_MAP = (
    ("surat izin", "surat_izin"),
    ("footage wajib", "footage_wajib"),
    ("produk akhir", "produk_akhir"),
    ("produk", "produk_akhir"),
    ("testimoni", "testimoni"),
    ("testimonial", "testimoni"),
    ("poster", "poster"),
    ("logo", "logo"),
    (" qr ", "qr"),
    ("brief", "brief"),
    ("hook", "hook"),
    ("cta", "cta"),
    ("ajakan", "cta"),
    ("b-roll", "b_roll"),
    ("b roll", "b_roll"),
    ("isi", "isi"),
)


class ClippoImportError(RuntimeError):
    pass


def bersihkan_teks(teks: str) -> str:
    teks = html.unescape(teks or "")
    teks = re.sub(r"<script\b[^>]*>.*?</script>", " ", teks,
                  flags=re.I | re.S)
    teks = re.sub(r"<style\b[^>]*>.*?</style>", " ", teks,
                  flags=re.I | re.S)
    teks = re.sub(r"<br\s*/?>", "\n", teks, flags=re.I)
    teks = re.sub(r"</(?:p|div|li|tr|h[1-6])\s*>", "\n", teks,
                  flags=re.I)
    teks = re.sub(r"<[^>]+>", " ", teks)
    teks = re.sub(r"[ \t]+", " ", teks)
    teks = re.sub(r"\n\s*\n+", "\n", teks)
    return teks.strip()


def dari_url(url: str, timeout: int = 30) -> str:
    if not re.match(r"^https?://", (url or "").strip(), flags=re.I):
        raise ClippoImportError("URL campaign Clippo harus diawali http:// atau https://")
    cookie = os.environ.get("CLIPPO_COOKIE", "").strip()
    headers = {
        "User-Agent": "Clip-Pro/2 Clippo importer",
        "Accept": "text/html,text/plain,*/*",
    }
    if cookie:
        headers["Cookie"] = cookie
    try:
        response = requests.get(url, headers=headers, timeout=timeout)
    except requests.RequestException as exc:
        raise ClippoImportError(f"Gagal mengambil halaman Clippo: {exc}") from exc
    if response.status_code in (401, 403):
        raise ClippoImportError(
            "Halaman Clippo login-gated atau sesi Cookie tidak sah "
            "(HTTP 401/403). Gunakan CLIPPO_COOKIE atau --from-html/--from-text."
        )
    if response.status_code >= 400:
        raise ClippoImportError(
            f"Gagal mengambil halaman Clippo (HTTP {response.status_code})."
        )
    content = response.text
    if adalah_login_gated(content):
        raise ClippoImportError(
            "Halaman Clippo login-gated. Set CLIPPO_COOKIE atau gunakan "
            "--from-html file / --from-text file (atau tempel teks di UI)."
        )
    return content


def adalah_login_gated(teks: str) -> bool:
    lower = bersihkan_teks(teks).lower()
    clues = (
        "login to continue", "silakan login", "silakan masuk",
        "masuk untuk melanjutkan", "sign in to continue",
        "akses campaign memerlukan login",
    )
    if any(clue in lower for clue in clues):
        return True
    return bool(re.search(r"<title[^>]*>\s*(login|masuk)\b", teks, re.I))


def _url_masuk(teks: str) -> list[str]:
    return re.findall(
        r"https?://[^\s<>\]\"',)]+",
        teks,
        flags=re.I,
    )


def jenis_link(url: str) -> tuple[str, str]:
    lower = url.lower()
    if "zodia" in lower or "zodia.mybati" in lower:
        path = urlparse(url).path.lower()
        folder = any(mark in path for mark in ("folder", "/s/", "/d/"))
        return ("zodia_folder" if folder else "zodia_file",
                "zodia")
    if "docs.google.com/spreadsheets" in lower or "sheet" in lower:
        return "google_sheet", "sheet"
    if "docs.google.com/document" in lower or "docs.google.com" in lower:
        return "google_doc", "docs"
    if "drive.google.com" in lower:
        folder = "folders/" in lower or "/folder" in lower
        return ("drive_folder" if folder else "drive_file", "drive")
    if "youtube.com" in lower or "youtu.be" in lower:
        return "youtube", "youtube"
    if "tiktok.com" in lower:
        return "tiktok", "tiktok"
    if "instagram.com" in lower:
        return "instagram", "instagram"
    return "file_langsung", "lainnya"


def _guess_role(label: str) -> tuple[str, str | None]:
    lower = f" {label.lower()} "
    priority = (
        ("surat izin", "surat_izin"),
        ("footage wajib", "footage_wajib"),
        ("aset per angle", "footage_wajib"),
        ("produk akhir", "produk_akhir"),
        ("testimoni", "testimoni"),
        ("testimonial", "testimoni"),
        ("poster", "poster"),
        ("logo", "logo"),
        ("brief", "brief"),
        ("hook", "hook"),
        ("cta", "cta"),
        ("ajakan", "cta"),
        ("b-roll", "b_roll"),
        ("b roll", "b_roll"),
        ("footage", "footage_wajib"),
        ("qr", "qr"),
        ("podcast", "isi"),
        ("video", "isi"),
    )
    for needle, role in priority:
        if needle in lower:
            return role, None
    matches = [role for needle, role in PERAN_MAP if needle in lower]
    if len(set(matches)) == 1:
        return matches[0], None
    if not matches:
        return "umum", (
            f"Peran bahan tidak pasti untuk label: {label or '(tanpa label)'}. "
            "Pilih hook/isi/cta/produk_akhir/testimoni/footage_wajib/"
            "poster/logo/qr/brief/surat_izin."
        )
    # Dua kata cocok pada label yang sama (mis. "produk akhir") tidak dianggap ambigu.
    unique = list(dict.fromkeys(matches))
    if len(unique) == 1:
        return unique[0], None
    return "umum", f"Peran bahan ambigu untuk label: {label}"


def _extract_platform(text: str) -> list[str]:
    found: list[str] = []
    for keyword, platform in (
        ("tiktok", "tiktok"),
        ("instagram", "instagram"),
        ("youtube", "youtube"),
        ("facebook", "facebook"),
    ):
        if re.search(rf"\b{keyword}\b", text, re.I):
            found.append(platform)
    return found or ["tiktok"]


def _extract_named(text: str, names: Iterable[str]) -> str:
    pattern = r"^\s*(?:"
    pattern += "|".join(re.escape(name) for name in names)
    pattern += r")\s*[:\-]\s*(.+?)\s*$"
    match = re.search(pattern, text, re.I | re.M)
    return match.group(1).strip() if match else ""


def _extract_dates(text: str) -> str:
    match = re.search(
        r"\b(?:mulai|tanggal mulai|start)\s*[:\-]?\s*"
        r"(\d{1,2}[\-/]\d{1,2}[\-/]\d{2,4}|"
        r"\d{4}[\-/]\d{1,2}[\-/]\d{1,2}|"
        r"\d{1,2}\s+[A-Za-z]+\s+\d{4})",
        text,
        re.I,
    )
    return match.group(1).strip() if match else ""


def _extract_hashtags(text: str) -> list[str]:
    values = re.findall(r"#[A-Za-z0-9_]+", text)
    return list(dict.fromkeys(values))


def _extract_tags(text: str) -> list[str]:
    values = re.findall(r"@[A-Za-z0-9_.]+", text)
    return list(dict.fromkeys(values))


def parse_angka_indonesia(teks: str | int | float | None) -> int | float | None:
    """Normalisasi angka Indonesia untuk ribuan/titik dan desimal/koma."""
    if isinstance(teks, bool) or teks is None:
        return None
    if isinstance(teks, int):
        return teks
    if isinstance(teks, float):
        return teks if teks.is_integer() else teks

    raw = str(teks).strip()
    if not raw:
        return None
    raw = re.sub(
        r"(?i)\s*(?:%|persen|views?|viewers?|tayangan|penayangan|"
        r"impresi)\s*$",
        "",
        raw,
    )
    raw = raw.replace("\u00a0", "").replace(" ", "")
    raw = re.sub(r"(?i)(?:rp|idr)\s*", "", raw)
    raw = raw.lstrip("$€£")
    raw = raw.replace("_", "")

    # Pisahkan tanda desimal yang eksplisit dengan koma.
    if "," in raw:
        parts = raw.split(",")
        if len(parts) != 2:
            return None
        kiri, kanan = parts
        kiri = kiri.replace(".", "")
        if not kiri.isdigit() or not kanan.replace("-", "").isdigit():
            return None
        try:
            return float(f"{kiri}.{kanan}")
        except (TypeError, ValueError):
            return None

    raw = raw.strip("+")
    raw = raw.rstrip(".,")
    if not raw:
        return None

    if "." in raw:
        groups = raw.split(".")
        if not all(part.isdigit() for part in groups):
            return None
        # Format Indonesia: satu atau banyak titik pemisah ribuan.
        # Contoh 1.000, 12.345, dan 1.000.000.
        if len(groups) >= 2 and all(len(part) == 3 for part in groups[1:]):
            return int("".join(groups))
        # Titik tunggal dengan sisa bukan tiga digit diperlakukan desimal.
        if len(groups) == 2:
            try:
                value = float(f"{groups[0]}.{groups[1]}")
                return int(value) if value.is_integer() else value
            except (TypeError, ValueError):
                return None
        return None

    if raw.isdigit():
        return int(raw)
    if re.fullmatch(r"-?\d+", raw):
        return int(raw)
    return None


def _parse_angka_int(teks: str | int | float | None) -> int | None:
    value = parse_angka_indonesia(teks)
    if value is None:
        return None
    if isinstance(value, float):
        if not value.is_integer():
            return None
        return int(value)
    return int(value)


def _parse_angka_float(teks: str | int | float | None) -> float | None:
    value = parse_angka_indonesia(teks)
    if value is None:
        return None
    return float(value)


def _extract_duration(text: str) -> tuple[int | None, int | None]:
    match = re.search(
        r"(?:durasi|duration)\s*[:\-]?\s*(\d+)\s*(?:-|sampai|sd|–|—)\s*(\d+)\s*(?:detik|seconds?|s)\b",
        text,
        re.I,
    )
    if match:
        return int(match.group(1)), int(match.group(2))
    match = re.search(
        r"(?:durasi|duration)\s*[:\-]?\s*(\d+)\s*(?:detik|seconds?|s)\b",
        text,
        re.I,
    )
    if match:
        value = int(match.group(1))
        return value, value
    return None, None


def _extract_money(text: str, manual: list[dict] | None = None) -> dict:
    lower = text.lower()
    jenis = "cpm" if re.search(r"\bcpm\b", lower) else ""
    if not jenis and re.search(r"per\s*(?:video|konten)", lower):
        jenis = "per_video"
    match = re.search(
        r"(?:bayaran|fee|cpm|per video)[^\n]{0,60}"
        r"(rp[\s.]*[\d.,]+|idr[\s]*[\d.,]+|[$€]\s*[\d.,]+)",
        text,
        re.I,
    )
    nilai_raw = match.group(1).strip() if match else ""
    nilai = _parse_angka_int(nilai_raw) if nilai_raw else None
    if not nilai_raw and manual is not None:
        for line in text.splitlines():
            if re.search(r"\b(?:bayaran|fee|cpm)\b|per\s+(?:video|konten)", line, re.I):
                manual.append({"teks": "Nilai bayaran tidak terbaca"})
                break
    if nilai_raw and nilai is None and manual is not None:
        manual.append({
            "teks": f"Nilai bayaran tidak terbaca: {nilai_raw}"
        })

    klaim_raw = ""
    for line in text.splitlines():
        if not re.search(r"\b(?:klaim|maks(?:imal)?\s*(?:klaim|views?)?)\b", line, re.I):
            continue
        klaim_match = re.search(
            r"(\d[\d.,]*(?:\s+\d[\d.,]*)*)\s*(?:views?|view)\b",
            line,
            re.I,
        )
        if klaim_match:
            klaim_raw = klaim_match.group(1).strip()
            break
    klaim_maks_views = _parse_angka_int(klaim_raw) if klaim_raw else None
    if klaim_raw and klaim_maks_views is None and manual is not None:
        manual.append({
            "teks": f"Klaim maks views tidak terbaca: {klaim_raw}"
        })

    budget_match = re.search(
        r"sisa(?:\s+budget)?\s*[:\-]?\s*(\d[\d.,]*)\s*%",
        text,
        re.I,
    )
    budget_raw = budget_match.group(1).strip() if budget_match else ""
    budget = _parse_angka_float(budget_raw) if budget_raw else None
    if budget_raw and budget is None and manual is not None:
        manual.append({
            "teks": f"Sisa budget persen tidak terbaca: {budget_raw}%"
        })
    return {
        "jenis": jenis,
        "nilai": nilai if nilai is not None else "",
        "klaim_maks_views": klaim_maks_views,
        "sisa_budget_persen": budget,
    }


def _extract_hook(text: str) -> dict:
    wajib = _extract_named(text, ("hook wajib", "hook exact", "wajib hook"))
    maks_match = re.search(
        r"hook.{0,30}?(\d+)\s*(?:detik|s)\b",
        text,
        re.I,
    )
    alternatif = []
    alt_match = re.search(
        r"(?:hook alternatif|alternatif hook)\s*[:\-]\s*(.+)",
        text,
        re.I | re.M,
    )
    if alt_match:
        alternatif = [
            item.strip(" .")
            for item in re.split(r"[;\n]", alt_match.group(1))
            if item.strip()
        ]
    return {
        "maks_detik": int(maks_match.group(1)) if maks_match else None,
        "wajib_persis": wajib,
        "alternatif": alternatif,
        "sumber": "",
    }


def _extract_keranjang(text: str) -> tuple[bool, int | None]:
    active = bool(re.search(r"keranjang\s+kuning", text, re.I))
    match = re.search(
        r"(?:keranjang\s+kuning)[^\n]{0,80}?(\d+)\s*hari",
        text,
        re.I,
    )
    return active, int(match.group(1)) if match else None


def _extract_ai_editing(text: str) -> str:
    lower = text.lower()
    if "ai editing" in lower or "ai-editing" in lower:
        if re.search(r"ai[- ]editing.{0,40}dilarang|dilarang.{0,40}ai[- ]editing", lower):
            return "dilarang"
        if "caption saja" in lower:
            return "boleh_caption_saja"
        if "boleh" in lower:
            return "boleh"
    return "tidak_disebut"


def _extract_larangan(text: str) -> list[dict]:
    known = (
        ("reupload tanpa edit", "reupload_tanpa_edit"),
        ("overclaim", "overclaim"),
        ("klaim tanpa bukti", "klaim_tanpa_bukti"),
        ("brand lain", "brand_lain_tampil"),
        ("kompetitor", "bahas_kompetitor"),
        ("ubah konteks", "ubah_konteks"),
        ("gossip", "gosip_sensitif"),
        ("gossip", "gosip_sensitif"),
        ("gosip", "gosip_sensitif"),
        ("bot view", "bot_view_boosting"),
        ("wajah anak", "wajah_anak_orang_lain"),
        ("clickbait", "clickbait_berlebihan"),
        ("sebut angka", "sebut_angka"),
    )
    found = []
    lower = text.lower()
    for needle, kode in known:
        if needle in lower:
            if kode not in [item["kode"] for item in found]:
                found.append({"kode": kode, "teks": needle, "aksi": "larangan"})
    return found


def _extract_moment(text: str) -> list[str]:
    moments = []
    for match in re.finditer(
        r"(?:momen wajib|wajib menyertakan|wajib ada)\s*[:\-]\s*(.+)",
        text,
        re.I,
    ):
        for item in re.split(r"[;\n]", match.group(1)):
            item = item.strip(" .")
            if item:
                moments.append(item)
    return list(dict.fromkeys(moments))


def _extract_submit(text: str, manual: list[dict] | None = None) -> dict:
    def count(pattern: str, label: str) -> int | None:
        match = re.search(pattern, text, re.I)
        if not match:
            return None
        raw = match.group(1).strip()
        value = _parse_angka_int(raw)
        if value is None and manual is not None:
            manual.append({"teks": f"{label} tidak terbaca: {raw}"})
        return value

    like_match = re.search(
        r"(?:minimal|min\.?|minimum)?\s*like\s*rate\s*[:\-]?\s*"
        r"(\d[\d.,]*)\s*%",
        text,
        re.I,
    )
    if not like_match:
        like_match = re.search(
            r"like\s*rate[^\d]*(\d[\d.,]*)\s*%",
            text,
            re.I,
        )
    if not like_match:
        like_match = re.search(
            r"(?:minimal|min\.?|minimum)\s+(?:sebanyak\s+)?"
            r"(\d[\d.,]*)\s*%\s*(?:like\s*rate|engagement)",
            text,
            re.I,
        )
    like_raw = like_match.group(1).strip() if like_match else ""
    like_rate = _parse_angka_float(like_raw) if like_raw else None
    if like_raw and like_rate is None and manual is not None:
        manual.append({
            "teks": f"Like rate tidak terbaca: {like_raw}%"
        })
    if manual is not None:
        for line in text.splitlines():
            lower = line.lower()
            if re.search(r"(?:minimal|min\.?|minimum)", lower) and re.search(
                    r"(?:views?|view)\b", lower) and like_raw == "":
                if not re.search(r"\d[\d.,]*(?:\s+\d[\d.,]*)*", line):
                    manual.append({"teks": f"Minimal views tidak terbaca: {line.strip()}"})
            if re.search(r"like\s*rate|engagement", lower) and "%" in line:
                if like_match is None:
                    manual.append({"teks": f"Like rate tidak terbaca: {line.strip()}"})

    return {
        "min_followers": count(
            r"(?:minimal|min\.?|minimum)\s+(\d[\d.,]*)\s+followers",
            "Minimal followers",
        ),
        "min_views": count(
            r"(?:minimal|min\.?|minimum)\s+"
            r"(\d[\d.,]*(?:\s+\d[\d.,]*)*)\s+(?:views|view)",
            "Minimal views",
        ),
        "min_like_rate_persen": like_rate,
        "retensi_hari": count(
            r"retensi\s*(?:\d*\s+hari|[:\-]?\s*)(\d[\d.,]*)\s*hari",
            "Retensi hari",
        ),
    }


def _extract_product(text: str) -> tuple[dict, list[str]]:
    needs = []
    nama = _extract_named(text, ("nama produk", "brand"))
    if not nama:
        match = re.search(
            r"^produk\s*[:\-]\s*(.+?)\s*$",
            text,
            re.I | re.M,
        )
        nama = match.group(1).strip() if match else ""
    posisi = ""
    match = re.search(r"produk.{0,50}(awal|akhir|bebas)", text, re.I)
    if match:
        posisi = match.group(1).lower()
    masuk = re.search(
        r"produk.{0,80}(\d+)\s*(?:detik|s)\b",
        text,
        re.I,
    )
    wajib = bool(re.search(r"(?:produk|brand).{0,50}(wajib|harus)", text, re.I))
    if not nama:
        needs.append({"teks": "Nama produk belum pasti diekstrak dari halaman"})
    if wajib and not posisi:
        needs.append({"teks": "Posisi produk wajib tetapi posisi/timing belum pasti"})
    return {
        "nama": nama,
        "alias": [],
        "link": "",
        "wajib_tampil": wajib,
        "wajib_dibahas": wajib,
        "posisi": posisi or "bebas",
        "masuk_maks_detik": int(masuk.group(1)) if masuk else None,
        "durasi_min_detik": None,
        "durasi_maks_detik": None,
        "hard_selling": "bebas",
    }, needs


def _extract_materials(text: str) -> tuple[list[dict], list[dict]]:
    materials: list[dict] = []
    manual: list[dict] = []
    urls = _url_masuk(text)
    for index, url in enumerate(urls, 1):
        start = max(0, text.find(url) - 180)
        line_start = text.rfind("\n", 0, text.find(url)) + 1
        context = text[start:text.find(url)].replace("\n", " ")
        label_match = re.findall(r"[^\n]{1,100}", text[line_start:text.find(url)])
        label = ""
        if label_match:
            label = label_match[-1].strip()
        if not label:
            label = context[-100:].strip(" \t:-")
        label = re.sub(r"https?://.*$", "", label).strip(" -\t")
        if not label:
            label = "Materi campaign"
        peran, uncertainty = _guess_role(label)
        jenis, link_kind = jenis_link(url)
        wajib = bool(re.search(r"\b(?:wajib|required)\b", label, re.I))
        cara_pakai = (
            "aset_utuh"
            if peran not in {"isi", "b_roll", "testimoni"}
            else "transkrip_dan_pilih_segmen"
        )
        item = {
            "id": f"B{index:02d}",
            "nama": label,
            "peran": peran,
            "jenis": jenis,
            "url": url,
            "path": "",
            "wajib": wajib,
            "gabung": peran not in {"footage_wajib", "hook"},
            "cara_pakai": cara_pakai,
            "kelompok": link_kind,
            "subfolder": [],
            "angle": "",
            "key_message": "",
            "timecode_penting": [],
            "perkiraan_ukuran_mb": None,
            "catatan": "",
        }
        materials.append(item)
        if uncertainty:
            manual.append({"teks": uncertainty})
    return materials, manual


def parse_campaign_text(teks: str, campaign_url: str = "") -> dict:
    if isinstance(teks, bytes):
        teks = teks.decode("utf-8", errors="replace")
    teks = bersihkan_teks(teks)
    if not teks.strip():
        raise ClippoImportError("Teks/HTML campaign kosong")
    if adalah_login_gated(teks):
        raise ClippoImportError(
            "Halaman Clippo login-gated. Set CLIPPO_COOKIE atau gunakan "
            "--from-html/--from-text."
        )

    name = _extract_named(teks, ("nama campaign", "campaign", "judul"))
    if not name:
        for line in teks.splitlines():
            line = line.strip()
            if line and not line.startswith(("http://", "https://")):
                name = line[:160]
                break

    platform = _extract_platform(teks)
    kategori = _extract_named(teks, ("kategori", "category"))
    mulai = _extract_dates(teks)
    durasi_min, durasi_maks = _extract_duration(teks)
    bayaran_manual: list[dict] = []
    bayaran = _extract_money(teks, bayaran_manual)
    hook = _extract_hook(teks)
    product, product_manual = _extract_product(teks)
    yellow, yellow_days = _extract_keranjang(teks)
    ai_editing = _extract_ai_editing(teks)
    materials, material_manual = _extract_materials(teks)
    larangan = _extract_larangan(teks)
    hashtags = _extract_hashtags(teks)
    tags = _extract_tags(teks)
    moments = _extract_moment(teks)

    syarat_match = re.search(
        r"(?:syarat submit|submission requirements)\s*[:\-]?\s*(.+)",
        teks,
        re.I,
    )
    checklist = []
    if syarat_match:
        checklist = [
            item.strip(" .")
            for item in re.split(r"[;\n]", syarat_match.group(1))
            if item.strip()
        ]

    submit_manual: list[dict] = []
    syarat_submit = _extract_submit(teks, submit_manual)
    manual = product_manual + material_manual + bayaran_manual + submit_manual
    qr_wajib = bool(re.search(r"\bqr\b.{0,40}(wajib|required|harus)", teks, re.I))

    data = {
        "versi_skema": 2,
        "nama": name,
        "platform": platform,
        "bahasa": "id",
        "campaign": {
            "nama": name,
            "url": campaign_url,
            "platform": platform,
            "bahasa": "id",
            "kategori": kategori,
            "mulai": mulai,
            "berakhir": "",
            "bayaran": bayaran,
            "durasi_detik": {"min": durasi_min, "maks": durasi_maks},
            "kualitas": {
                "resolusi_min": "",
                "rasio": "",
                "subtitle": False,
                "watermark_logo": False,
            },
            "ai_editing": ai_editing,
            "keranjang_kuning": yellow,
            "keranjang_kuning_min_hari": yellow_days,
            "cta": _extract_named(teks, ("cta", "ajakan")),
            "spark_code": "",
            "qr_wajib": qr_wajib,
        },
        "produk": product,
        "hook": hook,
        "bahan": materials,
        "aturan": {
            "wajib": [],
            "momen_wajib": moments,
            "larangan": larangan,
            "do": [],
            "dont": [],
        },
        "posting": {
            "hashtags": hashtags,
            "tags": tags,
            "caption_wajib": "",
        },
        "syarat_submit": syarat_submit,
        "checklist": checklist,
        "perlu_cek_manual": manual,
        "brief": {"teks": teks, "file": "brief.txt", "url": ""},
        "render": {"caption": ai_editing != "dilarang"},
    }
    data = __import__("project_manifest").isi_skema_v2_dari_brief(data, teks)
    return data


def buatl_ringkasan(data: dict) -> str:
    campaign = data["campaign"]
    bayaran = campaign["bayaran"]
    durasi = campaign["durasi_detik"]
    produk = data["produk"]
    hook = data["hook"]
    bayaran_teks = (
        f"{bayaran['jenis'] or '(kosong)'} "
        f"{bayaran['nilai'] or ''}".rstrip()
    )
    lines = [
        "# Ringkasan impor Clippo",
        "",
        f"- Nama: {campaign['nama']}",
        f"- Platform: {', '.join(campaign['platform'])}",
        f"- Kategori: {campaign['kategori'] or '(kosong)'}",
        f"- Mulai: {campaign['mulai'] or '(kosong)'}",
        f"- Bayaran: {bayaran_teks}",
        f"- Durasi: {durasi['min'] or '-'}-{durasi['maks'] or '-'} detik",
        f"- Produk: {produk['nama'] or '(belum pasti)'}",
        "- Posisi/timing produk: "
        f"{produk['posisi'] or '(kosong)'} / "
        f"{produk['masuk_maks_detik'] or '-'} detik",
        f"- Hook wajib: {hook['wajib_persis'] or '(kosong)'}",
        f"- Keranjang kuning: {'ya' if campaign['keranjang_kuning'] else 'tidak'}"
        f" ({campaign['keranjang_kuning_min_hari'] or '-'} hari)",
        f"- AI editing: {campaign['ai_editing']}",
        "",
        "## Bahan",
    ]
    for item in data["bahan"]:
        lines.append(
            f"- [{item['id']}] {item['nama']} | peran={item['peran']} "
            f"| jenis={item['jenis']} | wajib={'ya' if item['wajib'] else 'tidak'} "
            f"| {item['url']}"
        )
    if data["perlu_cek_manual"]:
        lines.extend(["", "## Perlu cek manual"])
        for item in data["perlu_cek_manual"]:
            text = item.get("teks") if isinstance(item, dict) else str(item)
            lines.append(f"- {text}")
    return "\n".join(lines) + "\n"


def impor_ke_folder(
    data: dict,
    folder: str | Path,
) -> dict:
    folder = Path(folder)
    if folder.exists() and (folder / "project.yaml").exists():
        raise ClippoImportError(f"Project sudah ada: {folder / 'project.yaml'}")
    folder.mkdir(parents=True, exist_ok=True)
    yaml_path = folder / "project.yaml"
    brief_path = folder / "brief.txt"
    summary_path = folder / "ringkasan-clippo.md"

    yaml_path.write_text(
        yaml.safe_dump(data, allow_unicode=True, sort_keys=False,
                       default_flow_style=False),
        encoding="utf-8",
    )
    brief_path.write_text(data["brief"]["teks"], encoding="utf-8")
    summary_path.write_text(buatl_ringkasan(data), encoding="utf-8")
    return {
        "folder": str(folder),
        "project_yaml": str(yaml_path),
        "brief": str(brief_path),
        "ringkasan": str(summary_path),
    }
