"""Panduan edit manual (mode project Clippo).

Menghasilkan output/panduan-edit.md: instruksi teks yang bisa diikuti
operator untuk memotong sendiri di CapCut / editor lain, tanpa render
otomatis. Isinya per klip:

  - file sumber + potong dari menit:detik berapa sampai berapa
    (plus detik desimal untuk presisi)
  - durasi, cuplikan transkrip, catatan produk/hook dari penilaian
  - caption nyala/mati sesuai pengaturan project
  - hashtag wajib + tag untuk caption posting

Sumber data: segmen-terpilih.json (hasil approve). Bila belum ada,
jatuh ke kandidat-segmen.json dan ditandai sebagai kandidat.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import assembler
import segment_selector as sel


def _fmt(d: float) -> str:
    m, s = divmod(float(d), 60)
    return f"{int(m):02d}:{s:05.2f}"


def _sumber_segmen(folder: Path) -> tuple[list[dict], str]:
    terpilih = Path(folder) / "segmen-terpilih.json"
    if terpilih.exists():
        data = json.loads(terpilih.read_text(encoding="utf-8"))
        return data["terpilih"], "segmen terpilih (sudah disetujui operator)"
    kandidat = Path(folder) / "kandidat-segmen.json"
    if kandidat.exists():
        return (json.loads(kandidat.read_text(encoding="utf-8")),
                "KANDIDAT — belum disetujui, jalankan approve dulu bila perlu")
    raise FileNotFoundError(
        "Belum ada segmen: jalankan select (dan approve) dulu.")


def buat_panduan(folder: Path) -> Path:
    folder = Path(folder)
    aturan = sel.muat_aturan(folder)
    segmen, keterangan = _sumber_segmen(folder)
    caption = assembler.pengaturan_caption(folder)
    min_d, maks_d = sel.rentang_durasi(aturan)
    produk = (aturan.get("produk") or {}).get("nama") or "-"
    maks_produk = aturan.get("produk_masuk_maks_detik")
    hashtags = " ".join(aturan.get("hashtags") or [])
    tags = " ".join(aturan.get("tags") or [])

    b: list[str] = []
    b.append(f"# Panduan Edit Manual — {folder.name}")
    b.append("")
    b.append(f"Sumber segmen: {keterangan}.")
    b.append("")
    b.append("## Aturan campaign (ringkas)")
    b.append(f"- Durasi klip: {min_d}–{maks_d} detik")
    if maks_produk is not None:
        b.append(f"- Produk ({produk}) wajib sudah dibahas sebelum "
                 f"detik ke-{maks_produk} di tiap klip")
    b.append(f"- Hook menarik dalam {aturan.get('hook_maks_detik') or 5} "
             "detik pertama")
    for l in aturan.get("larangan", []):
        pesan = (l.get("pesan") or "").strip()
        pesan = re.sub(r"^dilarang\s+", "", pesan, flags=re.IGNORECASE)
        b.append(f"- Dilarang: {pesan}")
    for p in aturan.get("peringatan", []):
        b.append(f"- Catatan operator [{p.get('level')}]: {p.get('pesan')}")
    b.append("")
    b.append("## Cara pakai")
    b.append("1. Buka file sumber di CapCut, potong sesuai rentang tiap klip.")
    b.append("2. Atur rasio 9:16 (1080x1920), posisikan crop ke subjek/produk.")
    b.append("3. Caption: " + (
        "BUAT caption kata-per-kata dari ucapan di klip."
        if caption else
        "JANGAN tambah caption — bahan sudah ada caption bakarnya."))
    b.append("4. Ekspor tiap klip sebagai file terpisah, lalu posting "
             "dengan caption posting di bawah.")
    b.append("")

    for i, k in enumerate(segmen, 1):
        b.append(f"## Klip {i} ({k['id']}) — {k['file']}")
        b.append(f"- Potong: **{_fmt(k['mulai'])} → {_fmt(k['selesai'])}** "
                 f"(detik {k['mulai']} sampai {k['selesai']}, "
                 f"durasi {k['durasi']} detik)")
        if k.get("produk_ke") is not None:
            b.append(f"- Produk disebut di detik ke-{k['produk_ke']} "
                     "dari awal klip")
        for a in k.get("alasan", []):
            # buang jargon skor "(+10)" — panduan ini buat diikuti manusia
            a = re.sub(r"\s*\([+-]\d+\)$", "", a)
            if a.startswith("Produk disebut di detik") \
                    and k.get("produk_ke") is not None:
                continue  # sudah ada baris produk_ke yang lebih presisi
            b.append("- " + a)
        if k.get("cuplikan"):
            b.append(f"- Isi ucapan: \"{k['cuplikan']}\"")
        b.append(f"- Caption posting: {hashtags} {tags}".rstrip())
        b.append("")

    out = folder / "output" / "panduan-edit.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text("\n".join(b), encoding="utf-8")
    return out
