"""Pengecek kepatuhan klip terhadap brief campaign (mode project Clippo).

Sumber kebenaran: aturan.json hasil `project.py analyze`. Yang dicek
per klip (dari manifest-klip.json; bila belum ada, dari
segmen-terpilih.json):

  a. durasi dalam rentang brief
  b. produk wajib dibahas, penyebutan pertama <= batas detik brief
  c. larangan sebut angka: tidak ada angka terucap di transkrip klip
  d. hook di detik-detik pertama (lemah = PERINGATAN, bukan GAGAL)
  e. footage hanya dari bahan/ (terpenuhi secara konstruksi)

Peringatan kuning dari brief (mis. larangan AI/Opus Clip) selalu
ditampilkan sebagai catatan operator — BUKAN kegagalan, sesuai
keputusan Bos Alto: apps ini operator-driven.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import segment_selector as sel


def _muat_entries(folder: Path) -> list[dict]:
    manifest = Path(folder) / "output" / "manifest-klip.json"
    if manifest.exists():
        return json.loads(manifest.read_text(encoding="utf-8"))
    terpilih = Path(folder) / "segmen-terpilih.json"
    if terpilih.exists():
        data = json.loads(terpilih.read_text(encoding="utf-8"))
        return [{"id": k["id"], "sumber": k["file"], "mulai": k["mulai"],
                 "selesai": k["selesai"], "file": None,
                 "durasi": k["durasi"], "caption": None}
                for k in data["terpilih"]]
    raise FileNotFoundError(
        "Belum ada klip: jalankan select -> approve -> build dulu.")


def _kata_klip(folder: Path, entry: dict) -> list[dict] | None:
    """Kata-kata transkrip di rentang klip; None bila cache tidak ada."""
    cache = Path(folder) / "transkrip" / (Path(entry["sumber"]).stem + ".json")
    if not cache.exists():
        return None
    segs = json.loads(cache.read_text(encoding="utf-8"))
    kata = sel.ratakan_kata(segs)
    return [w for w in kata
            if w["start"] >= entry["mulai"] and w["end"] <= entry["selesai"] + 0.05]


def cek_klip(folder: Path, entry: dict, aturan: dict,
             frasa_produk: list, angle: set) -> dict:
    hasil: list[dict] = []

    def tambah(aturan_nama: str, status: str, pesan: str) -> None:
        hasil.append({"aturan": aturan_nama, "status": status, "pesan": pesan})

    min_d, maks_d = sel.rentang_durasi(aturan)
    durasi = float(entry["durasi"])
    if min_d <= durasi <= maks_d:
        tambah("durasi", "LOLOS", f"Durasi {durasi} detik (rentang {min_d}–{maks_d})")
    else:
        tambah("durasi", "GAGAL",
               f"Durasi {durasi} detik di luar rentang {min_d}–{maks_d}")

    kata = _kata_klip(folder, entry)
    if kata is None:
        tambah("transkrip", "PERINGATAN",
               "Transkrip belum ada — cek produk/angka/hook dilewati")
    else:
        # (b) produk
        produk_wajib = bool(aturan.get("produk_wajib_dibahas")
                            or (aturan.get("produk") or {}).get("wajib_disebut"))
        maks_produk = aturan.get("produk_masuk_maks_detik")
        posisi_produk_akhir = aturan.get("produk_posisi") == "akhir"
        pertama = sel._cari_frasa(kata, frasa_produk)
        if pertama is None:
            if produk_wajib and not posisi_produk_akhir:
                tambah("produk", "GAGAL", "Produk tidak dibahas di klip ini")
            elif posisi_produk_akhir:
                tambah("produk", "PERINGATAN",
                       "Produk direncanakan di bagian akhir; cek footage/VO pembahasan produk 6–10 detik")
            else:
                tambah("produk", "PERINGATAN", "Produk tidak disebut (tidak wajib)")
        else:
            ke = pertama - float(entry["mulai"])
            if (not posisi_produk_akhir and maks_produk is not None
                    and ke > float(maks_produk)):
                tambah("produk", "GAGAL",
                       f"Produk baru disebut detik ke-{ke:.0f} (batas {maks_produk})")
            else:
                tambah("produk", "LOLOS", f"Produk disebut di detik ke-{ke:.0f}")

        # (c) larangan angka
        larangan = {l.get("kode") for l in aturan.get("larangan", [])}
        if "sebut_angka" in larangan:
            teks = " ".join(w["word"] for w in kata)
            angka = sel.cari_angka(teks)
            if angka:
                tambah("sebut_angka", "GAGAL",
                       f"Angka terucap di klip: {angka}")
            else:
                tambah("sebut_angka", "LOLOS", "Tidak ada angka terucap")

        if aturan.get("hard_selling_dilarang"):
            teks = " ".join(w["word"] for w in kata).lower()
            jual = sorted({k for k in sel.KATA_JUAL
                           if re.search(rf"\b{re.escape(k)}\b", teks)})
            if jual:
                tambah("hard_selling", "PERINGATAN",
                       f"Isyarat hard selling terdeteksi: {jual}; brief melarang")
            else:
                tambah("hard_selling", "LOLOS",
                       "Tidak ada isyarat hard selling yang terdeteksi")

        # (d) hook
        hook_detik = float(aturan.get("hook_maks_detik") or 5)
        awal = {sel._norm(w["word"]) for w in kata
                if w["start"] - float(entry["mulai"]) <= hook_detik}
        teks = " ".join(w["word"] for w in kata)
        teks_norm = re.sub(r"[^a-z0-9]+", " ", teks.lower()).strip()
        hook_wajib = str(aturan.get("hook_wajib") or "").strip()
        if hook_wajib:
            hook_norm = re.sub(r"[^a-z0-9]+", " ", hook_wajib.lower()).strip()
            if hook_norm and hook_norm in teks_norm:
                tambah("hook_wajib", "LOLOS", "Hook wajib tercantum persis")
            else:
                tambah("hook_wajib", "PERINGATAN",
                       f"Hook wajib belum terdeteksi persis: “{hook_wajib}”")
        elif (awal & sel.KATA_TANYA) or (awal & sel.KATA_SERU) or (awal & angle):
            tambah("hook", "LOLOS",
                   f"Ada indikator hook di {hook_detik:.0f} detik pertama")
        else:
            tambah("hook", "PERINGATAN",
                   f"Hook lemah: tidak ada kata tanya/seruan/angle di "
                   f"{hook_detik:.0f} detik pertama")

    # (e) footage dari bahan
    bahan = {p.name for p in sel.daftar_bahan(folder)}
    if entry["sumber"] in bahan:
        tambah("footage", "LOLOS", "Footage dari materi yang disediakan")
    else:
        tambah("footage", "GAGAL",
               f"Sumber {entry['sumber']} tidak ada di folder bahan/")

    status = "LOLOS"
    if any(h["status"] == "GAGAL" for h in hasil):
        status = "GAGAL"
    elif any(h["status"] == "PERINGATAN" for h in hasil):
        status = "PERINGATAN"
    return {"id": entry["id"], "file": entry.get("file"),
            "status": status, "cek": hasil}


def cek_project(folder: Path) -> dict:
    folder = Path(folder)
    aturan = sel.muat_aturan(folder)
    frasa = sel.kata_kunci_produk(aturan)
    angle, _persona = sel.himpunan_skor(aturan)
    entries = _muat_entries(folder)
    klip = [cek_klip(folder, e, aturan, frasa, angle) for e in entries]
    laporan = {
        "project": folder.name,
        "catatan_operator": [
            {"level": p.get("level", "kuning"), "kode": p.get("kode"),
             "pesan": p.get("pesan")}
            for p in aturan.get("peringatan", [])],
        "klip": klip,
    }
    (folder / "laporan-kepatuhan.json").write_text(
        json.dumps(laporan, indent=2, ensure_ascii=False), encoding="utf-8")
    (folder / "laporan-kepatuhan.md").write_text(
        _laporan_md(laporan), encoding="utf-8")
    return laporan


def _laporan_md(laporan: dict) -> str:
    baris = [f"# Laporan Kepatuhan — {laporan['project']}", ""]
    for c in laporan["catatan_operator"]:
        baris.append(f"> CATATAN OPERATOR [{c['level']}] {c['pesan']}")
    if laporan["catatan_operator"]:
        baris.append("")
    for k in laporan["klip"]:
        baris.append(f"## Klip {k['id']} — {k['status']}"
                     + (f" ({k['file']})" if k.get("file") else ""))
        for h in k["cek"]:
            baris.append(f"- [{h['status']}] {h['aturan']}: {h['pesan']}")
        baris.append("")
    return "\n".join(baris)
