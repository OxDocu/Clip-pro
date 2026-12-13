"""Paket pengajuan Clippo (mode project clip-pro).

Menghasilkan output/paket-pengajuan/ berisi:
  - caption-<id>.txt per klip: placeholder baris caption yang bisa
    diedit operator + hashtag wajib & tag dari brief (tidak mengarang
    klaim produk)
  - daftar-url.txt: klip dikelompokkan dalam batch maks 10 URL —
    sesuai format "Ajukan Klip" Clippo yang menerima maks 10 URL
    sekaligus — dengan placeholder URL TikTok per klip
  - checklist.md: langkah posting -> isi URL -> ajukan per batch
"""

from __future__ import annotations

import json
from pathlib import Path

import segment_selector as sel

PER_BATCH = 10


def _muat_entries(folder: Path) -> list[dict]:
    manifest = Path(folder) / "output" / "manifest-klip.json"
    if manifest.exists():
        return json.loads(manifest.read_text(encoding="utf-8"))
    terpilih = Path(folder) / "segmen-terpilih.json"
    if terpilih.exists():
        data = json.loads(terpilih.read_text(encoding="utf-8"))
        return [{"id": k["id"]} for k in data["terpilih"]]
    raise FileNotFoundError(
        "Belum ada klip: jalankan select -> approve -> build dulu.")


def buat_paket(folder: Path) -> dict:
    folder = Path(folder)
    aturan = sel.muat_aturan(folder)
    entries = _muat_entries(folder)
    hashtags = aturan.get("hashtags") or []
    tags = aturan.get("tags") or []

    paket = folder / "output" / "paket-pengajuan"
    paket.mkdir(parents=True, exist_ok=True)

    for e in entries:
        isi = [
            "[Tulis hook/caption di baris ini — jangan klaim di luar brief]",
            "",
            " ".join(hashtags + tags),
            "",
        ]
        (paket / f"caption-{e['id']}.txt").write_text(
            "\n".join(isi), encoding="utf-8")

    baris = [f"# Daftar URL Pengajuan — {folder.name}",
             "# Ajukan per batch lewat tombol \"Ajukan Klip\" di halaman "
             "campaign Clippo (maks 10 URL sekaligus).",
             "# Tempel URL TikTok tiap klip setelah diposting.", ""]
    batch_ke = 0
    for i in range(0, len(entries), PER_BATCH):
        batch_ke += 1
        baris.append(f"## Batch {batch_ke}")
        for e in entries[i:i + PER_BATCH]:
            baris.append(f"klip-{e['id']}: ")
        baris.append("")
    (paket / "daftar-url.txt").write_text("\n".join(baris), encoding="utf-8")

    checklist = [
        f"# Checklist Pengajuan — {folder.name}", "",
        "1. Baca laporan-kepatuhan.md — jangan ajukan klip berstatus GAGAL.",
        "2. Posting tiap klip ke TikTok dari akun yang terhubung ke Clippo "
        "(akun non-utama bila brief meminta), pakai caption dari "
        "caption-<id>.txt dan sematkan keranjang sesuai brief.",
        "3. Salin URL tiap video TikTok ke daftar-url.txt.",
        "4. Buka halaman campaign di Clippo -> \"Ajukan Klip\" -> tempel "
        "URL per batch (maks 10), setujui syaratnya, ajukan.",
        "5. Catat status tiap pengajuan di bawah ini.", "",
        "## Status", "",
    ]
    for e in entries:
        checklist.append(f"- [ ] klip-{e['id']}: diposting / diajukan / ditinjau")
    (paket / "checklist.md").write_text("\n".join(checklist) + "\n",
                                        encoding="utf-8")
    return {"folder": str(paket), "jumlah_klip": len(entries),
            "jumlah_batch": batch_ke}
