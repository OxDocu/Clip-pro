"""Ekspor potongan project apa adanya, tanpa reframe/crop/subtitle."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
PERAN_Dikenal = ("hook", "isi", "cta", "b-roll", "testimoni", "lainnya")


def _peran(folder: Path, segmen: dict) -> str:
    for kunci in ("peran", "role", "jenis"):
        nilai = str(segmen.get(kunci) or "").strip().lower()
        if nilai:
            nilai = nilai.replace("_", "-").replace(" ", "-")
            if nilai in PERAN_Dikenal:
                return nilai
            if "hook" in nilai:
                return "hook"
            if "b-roll" in nilai or "broll" in nilai or "footage" in nilai:
                return "b-roll"
            if "testimoni" in nilai or "testimonial" in nilai:
                return "testimoni"
            if "cta" in nilai or "ajakan" in nilai:
                return "cta"
            if "isi" in nilai or "konten" in nilai:
                return "isi"
            return "lainnya"

    try:
        import project_manifest
        m = project_manifest.muat_manifest(folder / "project.yaml")
        nama_sumber = []
        for sumber in m.sumber:
            nama_sumber.append(str(sumber.nama or "").lower())
        for aset in m.aset:
            if isinstance(aset, dict):
                nama_sumber.append(str(aset.get("nama") or "").lower())
    except Exception:
        nama_sumber = []

    sumber = str(segmen.get("file") or segmen.get("sumber") or "").lower()
    teks = " ".join(nama_sumber + [sumber])
    if "b-roll" in teks or "broll" in teks or "footage" in teks:
        return "b-roll"
    if "testimoni" in teks or "testimonial" in teks:
        return "testimoni"
    if "hook" in teks:
        return "hook"
    if "cta" in teks:
        return "cta"
    if "isi" in teks or "konten" in teks:
        return "isi"
    return "umum"


def _aman_nama(nama: str) -> str:
    aman = "".join(c if c.isalnum() or c in "-_" else "-" for c in nama)
    return "-".join(filter(None, aman.strip("-").split("-"))) or "segmen"


def _fmt_detik(d: float) -> str:
    d = max(0.0, float(d))
    jam = int(d // 3600)
    sisa = d - jam * 3600
    menit = int(sisa // 60)
    detik = sisa - menit * 60
    if jam:
        return f"{jam:02d}:{menit:02d}:{detik:06.3f}"
    return f"{menit:02d}:{detik:06.3f}"


def _fmt_timestamp_file(d: float) -> str:
    d = max(0.0, float(d))
    jam = int(d // 3600)
    sisa = d - jam * 3600
    menit = int(sisa // 60)
    detik = sisa - menit * 60
    return f"{jam:02d}{menit:02d}{detik:06.3f}".replace(".", "")


def _transkrip(folder: Path, segmen: dict) -> str:
    teks = str(segmen.get("transkrip") or segmen.get("cuplikan") or "").strip()
    if teks:
        return teks
    sumber = str(segmen.get("file") or segmen.get("sumber") or "")
    cache = folder / "transkrip" / f"{Path(sumber).stem}.json"
    if not cache.exists():
        return ""
    try:
        semua = json.loads(cache.read_text(encoding="utf-8-sig"))
    except (OSError, json.JSONDecodeError):
        return ""
    mulai = float(segmen.get("mulai", 0))
    selesai = float(segmen.get("selesai", 0))
    potongan = []
    for item in semua:
        st = float(item.get("start", 0))
        en = float(item.get("end", 0))
        if en >= mulai and st <= selesai:
            if item.get("text"):
                potongan.append(str(item["text"]).strip())
    return " ".join(potongan).strip()


def _ffmpeg() -> str | None:
    return shutil.which("ffmpeg")


def _probe(video: Path) -> dict:
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        return {}
    try:
        r = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "v:0",
             "-show_entries", "stream=width,height",
             "-of", "json", str(video)],
            capture_output=True, text=True, timeout=30)
        if r.returncode == 0:
            streams = json.loads(r.stdout).get("streams") or []
            if streams:
                return {"width": streams[0].get("width"),
                        "height": streams[0].get("height")}
    except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError):
        pass
    return {}


def _bersihkan_potongan(folder: Path) -> None:
    target = folder / "output" / "potongan"
    if target.exists():
        if target.is_symlink() or target.is_file():
            target.unlink()
        else:
            shutil.rmtree(target)
    target.mkdir(parents=True, exist_ok=True)
    return target


def _cari_bahan(folder: Path, segmen: dict) -> Path | None:
    nama = str(segmen.get("file") or segmen.get("sumber") or "").strip()
    kandidat = []
    if nama:
        kandidat.append(folder / "bahan" / nama)
        kandidat.append(folder / nama)
        kandidat.append(Path(nama))
    for p in kandidat:
        if p.is_file():
            return p.resolve()
    return None


def _potong(ffmpeg: str, sumber: Path, mulai: float, selesai: float,
            tujuan: Path) -> tuple[bool, str]:
    durasi = max(0.001, selesai - mulai)
    cmd = [
        ffmpeg, "-y", "-v", "error", "-noautorotate",
        "-i", str(sumber),
        "-ss", f"{mulai:.3f}", "-t", f"{durasi:.3f}",
        "-map", "0:v:0", "-map", "0:a?", "-sn", "-dn",
        "-map_metadata", "0",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", str(tujuan),
    ]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.TimeoutExpired) as e:
        return False, str(e)
    if r.returncode != 0:
        pesan = (r.stderr or r.stdout or f"ffmpeg exit {r.returncode}").strip()
        return False, pesan[-1000:]
    return True, "FFmpeg re-encode H.264/AAC; tanpa scale/crop/overlay/subtitle; "


def ekspor_potongan(folder: Path) -> dict:
    folder = Path(folder)
    p = folder / "segmen-terpilih.json"
    if not p.exists():
        raise ValueError(
            f"Belum ada segmen disetujui: {p} tidak ditemukan. "
            f"Jalankan approve dulu: project.py approve {folder} <id-segmen>")
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except json.JSONDecodeError as e:
        raise ValueError(f"segmen-terpilih.json tidak valid: {e}")
    terpilih = data.get("terpilih") if isinstance(data, dict) else None
    if not isinstance(terpilih, list) or not terpilih:
        raise ValueError(
            "Belum ada segmen disetujui. Jalankan seleksi lalu approve "
            "segmen dulu sebelum ekspor.")

    target = _bersihkan_potongan(folder)
    ffmpeg = _ffmpeg()
    entries = []
    gagal = []

    for segmen in terpilih:
        id_segmen = _aman_nama(str(segmen.get("id") or "segmen"))
        peran = _peran(folder, segmen)
        mulai = float(segmen.get("mulai", 0))
        selesai = float(segmen.get("selesai", mulai))
        durasi = round(max(0.0, selesai - mulai), 3)
        sumber_nama = str(segmen.get("file") or segmen.get("sumber") or "")
        sumber = _cari_bahan(folder, segmen)
        dir_peran = target / peran
        dir_peran.mkdir(parents=True, exist_ok=True)
        nama_file = (
            f"{id_segmen}-{peran}-{_fmt_timestamp_file(mulai)}"
            f"-{_fmt_timestamp_file(selesai)}.mp4"
        )
        out = dir_peran / nama_file
        transkrip = _transkrip(folder, segmen)
        entry = {
            "id": segmen.get("id"),
            "peran": peran,
            "sumber": sumber_nama,
            "mulai": mulai,
            "selesai": selesai,
            "durasi": durasi,
            "transkrip": transkrip,
            "skor": segmen.get("skor"),
            "produk_ke": segmen.get("produk_ke"),
            "alasan": segmen.get("alasan") or [],
            "file": str(out.relative_to(folder)).replace("\\", "/"),
        }
        if sumber is None:
            pesan = f"Bahan tidak ditemukan: {sumber_nama or '(nama kosong)'}"
            entry["status"] = "gagal"
            entry["error"] = pesan
            gagal.append(f"{segmen.get('id', 'segmen')}: {pesan}")
            entries.append(entry)
            continue
        if ffmpeg is None:
            pesan = "FFmpeg tidak ditemukan"
            entry["status"] = "gagal"
            entry["error"] = pesan
            gagal.append(f"{segmen.get('id', 'segmen')}: {pesan}")
            entries.append(entry)
            continue

        dimensi = _probe(sumber)
        ok, detail = _potong(ffmpeg, sumber, mulai, selesai, out)
        if not ok:
            entry["status"] = "gagal"
            entry["error"] = detail
            gagal.append(f"{segmen.get('id', 'segmen')}: ekspor gagal: {detail}")
        else:
            entry["status"] = "berhasil"
            entry["encoding"] = detail
            entry["dimensi_sumber"] = dimensi
            entry["dimensi_output"] = _probe(out)
        entries.append(entry)

    manifest = {
        "project": folder.name,
        "jumlah_berhasil": sum(e["status"] == "berhasil" for e in entries),
        "jumlah_gagal": len(gagal),
        "pilihan_encoding": (
            "Re-encode H.264/AAC. Potongan dipotong dengan -noautorotate "
            "tanpa scale, crop, reframe, overlay, atau subtitle bakar."
        ),
        "potongan": entries,
    }
    manifest_path = target / "manifest-potongan.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    lines = [
        f"# Potongan — {folder.name}",
        "",
        "Folder ini berisi potongan project terpisah untuk digabung manual.",
        "Encoding: re-encode H.264/AAC, dengan dimensi/framing asli; tanpa",
        "scale, crop, reframe, hook overlay, atau subtitle bakar.",
        "",
        "## Ringkasan",
        f"- Berhasil: {manifest['jumlah_berhasil']}",
        f"- Gagal: {manifest['jumlah_gagal']}",
        "",
        "## Daftar Potongan",
    ]
    for e in entries:
        lines.extend([
            "",
            f"### {e['id']} — {e['peran']}",
            f"- Status: {e['status']}",
            f"- File asal: `{e['sumber']}`",
            f"- Timestamp asal: {_fmt_detik(e['mulai'])}–"
            f"{_fmt_detik(e['selesai'])}",
            f"- Durasi: {e['durasi']} detik",
            f"- File: `{e['file']}`",
        ])
        if e.get("skor") is not None:
            lines.append(f"- Skor kandidat: {e['skor']}")
        if e.get("produk_ke") is not None:
            lines.append(f"- Produk disebut pada detik ke: {e['produk_ke']}")
        if e.get("alasan"):
            lines.append("- Alasan/skor:")
            for alasan in e["alasan"]:
                lines.append(f"  - {alasan}")
        if e.get("transkrip"):
            lines.append(f"- Transkrip: {e['transkrip']}")
        if e.get("error"):
            lines.append(f"- Error: {e['error']}")
    lines.extend([
        "",
        "## Checklist Brief",
        "- [ ] Periksa urutan potongan sebelum digabung",
        "- [ ] Jaga framing dan resolusi asli bahan",
        "- [ ] Tidak menambah crop vertikal atau reframe",
        "- [ ] Tidak menambah hook overlay",
        "- [ ] Tidak membakar subtitle",
        "- [ ] Pastikan audio dan transisi sudah sesuai brief",
    ])
    (target / "potongan.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")

    return {
        "folder": target,
        "manifest": manifest_path,
        "berhasil": manifest["jumlah_berhasil"],
        "gagal": len(gagal),
        "entries": entries,
        "daftar_gagal": gagal,
    }
