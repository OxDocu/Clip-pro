"""Ekspor potongan project apa adanya, tanpa reframe/crop/subtitle."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from pathlib import Path

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}
PERAN_Dikenal = (
    "hook", "isi", "cta", "b-roll", "testimoni", "produk-akhir",
    "footage-wajib", "poster", "logo", "qr", "surat-izin", "umum",
)


def _peran(folder: Path, segmen: dict) -> str:
    sumber_teks = " ".join([
        str(segmen.get("file") or "").strip(),
        str(segmen.get("sumber") or "").strip(),
        str(segmen.get("path") or "").strip(),
    ])

    def cocok_nama(nama, sumber):
        def normalisasi(teks):
            teks = str(teks).strip()
            if "://" not in teks:
                stem = Path(teks).stem if Path(teks).suffix.lower() in VIDEO_EXTS else teks
            else:
                stem = teks
            stem = stem.split("__", 1)[0]
            return "".join(ch for ch in stem.lower() if ch.isalnum())

        nama_norm = normalisasi(nama)
        sumber_norm = normalisasi(sumber)
        if not nama_norm or not sumber_norm:
            return False
        return nama_norm in sumber_norm or sumber_norm in nama_norm

    # Peran sumber adalah sumber kebenaran; nama bisa berasal dari prefix
    # fetch Drive/Zodia/YouTube, jadi cocokkan nama/basename secara longgar.
    try:
        import project_manifest
        m = project_manifest.muat_manifest(folder / "project.yaml")
        for bahan in m.bahan:
            kandidat_nama = [str(bahan.nama or "").strip()]
            if getattr(bahan, "nama", None):
                kandidat_nama.append(Path(str(bahan.nama)).name)
            for nama in kandidat_nama:
                if nama and cocok_nama(nama, sumber_teks):
                    nilai = str(bahan.peran or "").lower().replace("_", "-").replace(" ", "-")
                    if nilai in PERAN_Dikenal:
                        return nilai
                    if "produk" in nilai:
                        return "produk-akhir"
                    if "footage" in nilai:
                        return "footage-wajib"
                    if "hook" in nilai:
                        return "hook"
    except Exception:
        pass

    # Inferensi peran dari nama hasil fetch lama/subfolder, sebelum fallback
    # "b-roll" pada segmen lama agar Produk/General/Footage dipetakan benar.
    sumber = sumber_teks.lower()
    if "__produk" in sumber or "__produk__" in sumber:
        return "produk-akhir"
    if "__general" in sumber or ("general" in sumber and
                                 ("zodia" in sumber or "footage" in sumber)):
        return "isi"
    if "footage wajib" in sumber or "footage-wajib" in sumber:
        return "footage-wajib"
    if "podcast" in sumber or "video panjang" in sumber:
        return "isi"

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

    sumber = sumber_teks.lower()
    teks = sumber
    # Inferensi nama lama/subfolder. Urutan ini penting karena nama source
    # Zodia/Nextcloud dapat mengandung beberapa kata peran sekaligus.
    if "__produk" in teks or "__produk__" in teks:
        return "produk-akhir"
    if "__general" in teks or ("general" in teks and
                               ("zodia" in teks or "footage" in teks)):
        return "isi"
    if "footage wajib" in teks or "footage-wajib" in teks:
        return "footage-wajib"
    if "podcast" in teks or "video panjang" in teks:
        return "isi"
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


def _baca_pengaturan_encoding(folder: Path) -> dict:
    preset = "faster"
    crf = 18
    timeout_min = 600
    timeout_multiplier = 4.0
    config_path = folder
    if folder.is_dir():
        config_path = folder / "config.yaml"
    else:
        config_path = folder
    if not config_path.exists():
        config_path = Path(__file__).with_name("config.yaml")
    try:
        import yaml
    except ImportError:
        data = {}
    else:
        try:
            data = yaml.safe_load(
                config_path.read_text(encoding="utf-8")) or {}
        except (OSError, yaml.YAMLError):
            data = {}
    encode = data.get("encode", {}) if isinstance(data, dict) else {}
    ekspor = data.get("export_pieces", {}) if isinstance(data, dict) else {}
    preset = str(ekspor.get("preset", encode.get("preset", preset)))
    if preset not in {"ultrafast", "superfast", "veryfast", "faster",
                      "fast", "medium", "slow", "slower", "veryslow"}:
        preset = "faster"
    try:
        crf = int(ekspor.get("crf", encode.get("crf", crf)))
    except (TypeError, ValueError):
        crf = 18
    try:
        timeout_min = max(60, int(ekspor.get("timeout_min", timeout_min)))
    except (TypeError, ValueError):
        timeout_min = 600
    try:
        timeout_multiplier = max(
            1.0, float(ekspor.get("timeout_multiplier", timeout_multiplier)))
    except (TypeError, ValueError):
        timeout_multiplier = 4.0
    return {
        "preset": preset,
        "crf": crf,
        "timeout_min": timeout_min,
        "timeout_multiplier": timeout_multiplier,
    }


def _timeout_export(durasi: float, pengaturan: dict | None = None) -> int:
    durasi = max(0.001, float(durasi))
    pengaturan = pengaturan or {}
    minimum = int(pengaturan.get("timeout_min", 600))
    multiplier = float(pengaturan.get("timeout_multiplier", 4.0))
    return max(minimum, int(round(durasi * multiplier + 60)))


# Nama alternatif yang mudah dipakai test/integrasi untuk timeout berdurasi.
def _hitung_timeout(durasi: float, pengaturan: dict | None = None) -> int:
    return _timeout_export(durasi, pengaturan)


def _format_progress(i: int, total: int, nama: str, elapsed: float,
                     heartbeat: bool = False) -> str:
    status = "heartbeat" if heartbeat else "ekspor"
    return (f"[{status}] potongan {i}/{total} - {nama} "
            f"- elapsed {_fmt_detik(elapsed)}")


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


def _bersihkan_potongan(folder: Path, pertahankan: set[str] | None = None) -> Path:
    target = folder / "output" / "potongan"
    if target.exists():
        if target.is_symlink() or target.is_file():
            target.unlink()
        else:
            if pertahankan is None:
                shutil.rmtree(target)
            else:
                for child in target.rglob("*"):
                    if child.is_file() and child.suffix.lower() == ".mp4":
                        try:
                            path_rel = child.relative_to(folder).as_posix()
                        except ValueError:
                            path_rel = child.as_posix()
                        if path_rel not in pertahankan:
                            child.unlink()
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
            tujuan: Path, pengaturan: dict | None = None) -> tuple[bool, str]:
    durasi = max(0.001, selesai - mulai)
    pengaturan = pengaturan or {}
    preset = str(pengaturan.get("preset", "faster"))
    crf = int(pengaturan.get("crf", 18))
    timeout_detik = _timeout_export(durasi, pengaturan)
    cmd = [
        ffmpeg, "-y", "-v", "error", "-noautorotate",
        "-ss", f"{mulai:.3f}",
        "-i", str(sumber),
        "-t", f"{durasi:.3f}",
        "-map", "0:v:0", "-map", "0:a?", "-sn", "-dn",
        "-map_metadata", "0",
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
        "-c:a", "aac", "-b:a", "192k",
        "-movflags", "+faststart", str(tujuan),
    ]
    try:
        r = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout_detik)
    except subprocess.TimeoutExpired:
        if tujuan.exists() and tujuan.stat().st_size == 0:
            tujuan.unlink()
        return False, (
            f"Timeout setelah {timeout_detik} detik untuk segmen "
            f"durasi {durasi:.3f} detik"
        )
    except OSError as e:
        if tujuan.exists() and tujuan.stat().st_size == 0:
            tujuan.unlink()
        return False, (
            f"{e}; durasi segmen {durasi:.3f} detik; "
            f"timeout {timeout_detik} detik"
        )
    if tujuan.exists() and tujuan.stat().st_size == 0:
        tujuan.unlink()
    if r.returncode != 0:
        pesan = (r.stderr or r.stdout or f"ffmpeg exit {r.returncode}").strip()
        return False, (
            f"{pesan[-1000:]}; durasi segmen {durasi:.3f} detik; "
            f"timeout {timeout_detik} detik"
        )
    return True, "FFmpeg re-encode H.264/AAC; tanpa scale/crop/overlay/subtitle; "


def ekspor_potongan(folder: Path, only_ids: list[str] | None = None,
                    progress_callback=None) -> dict:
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

    hanya = {
        str(x).strip() for x in (only_ids or []) if str(x).strip()
    }
    if hanya:
        terpilih = [
            segmen for segmen in terpilih
            if str(segmen.get("id") or "").strip() in hanya
        ]
        if not terpilih:
            raise ValueError(
                "Tidak ada segmen terpilih yang cocok dengan --only: "
                + ", ".join(sorted(hanya)))

    target = folder / "output" / "potongan"
    target.mkdir(parents=True, exist_ok=True)
    pengaturan = _baca_pengaturan_encoding(folder)
    ffmpeg = _ffmpeg()
    entries = []
    gagal = []

    nama_dipertahankan = set()
    for segmen in terpilih:
        id_segmen = _aman_nama(str(segmen.get("id") or "segmen"))
        peran = _peran(folder, segmen)
        mulai = float(segmen.get("mulai", 0))
        selesai = float(segmen.get("selesai", mulai))
        durasi = round(max(0.0, selesai - mulai), 3)
        nama_file = (
            f"{id_segmen}-{peran}-{_fmt_timestamp_file(mulai)}"
            f"-{_fmt_timestamp_file(selesai)}.mp4"
        )
        nama_dipertahankan.add(
            (target / peran / nama_file).relative_to(folder).as_posix())
    _bersihkan_potongan(folder, nama_dipertahankan)

    total = len(terpilih)
    mulai_export = time.monotonic()
    for urutan, segmen in enumerate(terpilih, start=1):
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
        elapsed = time.monotonic() - mulai_export
        nama_tampil = str(segmen.get("id") or id_segmen)
        baris_progress = _format_progress(
            urutan, total, nama_tampil, elapsed)
        print(baris_progress, flush=True)
        if progress_callback:
            progress_callback(baris_progress)
        if out.is_file() and out.stat().st_size > 0:
            dimensi = _probe(sumber) if sumber is not None else {}
            entry["status"] = "berhasil"
            entry["encoding"] = "Dilewati: file utuh sudah ada."
            entry["dimensi_sumber"] = dimensi
            entry["dimensi_output"] = _probe(out)
            entries.append(entry)
            heartbeat = _format_progress(
                urutan, total, nama_tampil,
                time.monotonic() - mulai_export, heartbeat=True)
            print(heartbeat, flush=True)
            continue
        if out.is_file():
            out.unlink()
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
        ok, detail = _potong(
            ffmpeg, sumber, mulai, selesai, out, pengaturan)
        heartbeat = _format_progress(
            urutan, total, nama_tampil,
            time.monotonic() - mulai_export, heartbeat=True)
        print(heartbeat, flush=True)
        if progress_callback:
            progress_callback(heartbeat)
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
