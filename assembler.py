"""Perakit klip mode project Clippo.

Membaca segmen-terpilih.json (hasil persetujuan operator) dan merender
tiap segmen menjadi klip vertikal 9:16 memakai jalur render clip-pro
yang sudah ada: smart crop (reframe_engine) + render frame-by-frame
(frame_renderer) + subtitle kata-per-kata (clipforge.write_ass).

Caption/subtitle bersifat OPSIONAL (permintaan Bos Alto, 2026-12-08):
bahan dari brand kadang sudah punya caption bakar, jadi caption bisa
dimatikan per project lewat project.yaml:

    render:
      caption: false

atau dioverride per perintah: build --caption / build --tanpa-caption.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import segment_selector


def pengaturan_caption(folder: Path, override: bool | None = None) -> bool:
    """Tentukan caption nyala/mati: override CLI > project.yaml > nyala."""
    if override is not None:
        return override
    import project_manifest
    m = project_manifest.muat_manifest(Path(folder) / "project.yaml")
    return m.render_caption


def _timeline(video: Path, mulai: float, selesai: float,
              temp_dir: Path, stem: str) -> list:
    """Timeline smart crop; fallback crop tengah bila gagal/kosong."""
    import clipforge
    try:
        timeline, _ = clipforge.prepare_smart_crop(
            video_path=video, clip_start=mulai, clip_end=selesai,
            models_dir=clipforge.MODELS_DIR, temp_dir=temp_dir,
            out_stem=stem, cfg={})
        if timeline:
            return timeline
    except Exception as e:
        print(f"    Smart crop gagal ({e}), pakai crop tengah")
    cap = clipforge.cv2.VideoCapture(str(video))
    fw = int(cap.get(clipforge.cv2.CAP_PROP_FRAME_WIDTH))
    fh = int(cap.get(clipforge.cv2.CAP_PROP_FRAME_HEIGHT))
    cap.release()
    crop_w = int(fh * 9 / 16)
    center_x = max(0, (fw - crop_w) // 2)
    return [(0.0, center_x)]


def render_klip(video: Path, mulai: float, selesai: float, kata: list[dict],
                out_path: Path, temp_dir: Path, caption: bool) -> bool:
    """Render satu segmen jadi klip 9:16. caption=False = tanpa subtitle."""
    import clipforge
    temp_dir.mkdir(parents=True, exist_ok=True)
    stem = out_path.stem

    # 1. Ekstrak segmen sumber
    seg_path = temp_dir / f"{stem}_seg.mp4"
    r = clipforge.run([
        "ffmpeg", "-y", "-ss", f"{mulai:.2f}", "-to", f"{selesai:.2f}",
        "-i", str(video), "-c", "copy", str(seg_path)], silent=True)
    if r.returncode != 0:
        r = clipforge.run([
            "ffmpeg", "-y", "-ss", f"{mulai:.2f}", "-to", f"{selesai:.2f}",
            "-i", str(video), "-c:v", "libx264", "-preset", "veryfast",
            "-c:a", "aac", str(seg_path)], silent=True)
        if r.returncode != 0:
            print(f"    Gagal ekstrak segmen {stem}")
            return False

    # 2. Render frame-by-frame dengan crop timeline (audio dari segmen)
    raw_path = temp_dir / f"{stem}_raw.mp4"
    timeline = _timeline(video, mulai, selesai, temp_dir, stem)
    try:
        clipforge.render_frame_by_frame(
            video_path=seg_path, output_path=raw_path,
            timeline_sec=timeline,
            output_w=clipforge.OUTPUT_W, output_h=clipforge.OUTPUT_H,
            fps=30, audio_from_source=True,
            crf=clipforge.ENCODE_CRF, preset="veryfast")
    except Exception as e:
        print(f"    Frame render gagal {stem}: {e}")
        return False

    # 3. Caption opsional: bakar subtitle kata-per-kata, atau lewati
    if not caption:
        shutil.move(str(raw_path), str(out_path))
        return True
    ass_path = temp_dir / f"{stem}.ass"
    clipforge.write_ass(kata, mulai, selesai, ass_path)
    ass_escaped = str(ass_path).replace("\\", "/").replace(":", "\\:")
    r = subprocess.run([
        "ffmpeg", "-y", "-i", str(raw_path),
        "-vf", f"ass='{ass_escaped}'",
        "-c:v", "libx264", "-preset", clipforge.ENCODE_PRESET,
        "-crf", str(clipforge.ENCODE_CRF),
        "-threads", str(clipforge.ENCODE_THREADS),
        "-pix_fmt", "yuv420p", "-c:a", "copy",
        "-movflags", "+faststart", str(out_path)],
        capture_output=True, text=True)
    if r.returncode != 0:
        print(f"    Overlay subtitle gagal {stem}: {r.stderr[-300:]}")
        return False
    raw_path.unlink(missing_ok=True)
    return True


def build(folder: Path, caption_override: bool | None = None) -> tuple[list, list]:
    """Render semua segmen terpilih. Return (manifest entries, daftar gagal)."""
    import clipforge
    folder = Path(folder)
    p = folder / "segmen-terpilih.json"
    if not p.exists():
        raise FileNotFoundError(
            f"{p} tidak ada — jalankan dulu: project.py approve {folder} <id,...>")
    terpilih = json.loads(p.read_text(encoding="utf-8"))["terpilih"]
    caption = pengaturan_caption(folder, caption_override)

    bahan = {v.name: v for v in segment_selector.daftar_bahan(folder)}
    temp_dir = folder / "temp" / "build"
    entries: list[dict] = []
    gagal: list[str] = []
    for k in terpilih:
        video = bahan.get(k["file"])
        if video is None:
            gagal.append(f"{k['id']}: file bahan {k['file']} tidak ditemukan")
            continue
        segs = segment_selector.muat_transkrip(folder, video)
        kata = segment_selector.ratakan_kata(segs)
        out_path = folder / "output" / f"klip-{k['id']}.mp4"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        print(f"Render {k['id']}: {k['file']} "
              f"{k['mulai']}–{k['selesai']} (caption: {'nyala' if caption else 'mati'})")
        ok = render_klip(video, float(k["mulai"]), float(k["selesai"]),
                         kata, out_path, temp_dir / k["id"], caption)
        if not ok:
            gagal.append(f"{k['id']}: render gagal")
            continue
        entries.append({
            "id": k["id"],
            "sumber": k["file"],
            "mulai": k["mulai"],
            "selesai": k["selesai"],
            "file": out_path.name,
            "durasi": round(clipforge.get_duration(out_path), 1),
            "caption": caption,
        })
    manifest_path = folder / "output" / "manifest-klip.json"
    manifest_path.write_text(json.dumps(entries, indent=2, ensure_ascii=False),
                             encoding="utf-8")
    return entries, gagal
