#!/usr/bin/env python3
"""Tampilan web lokal untuk mode project Clippo (clip-pro).

Jalankan:  python project_app.py   lalu buka http://127.0.0.1:7860
Semua tombol memanggil perintah yang sama dengan CLI project.py.
Proses lama (unduh bahan, cari segmen, render) menampilkan output
berjalan + penanda waktu, jadi kelihatan hidup selama menunggu.
"""
import os
import queue
import subprocess
import sys
import threading
import time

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
        return gr.skip(), (f"Pemilih folder tidak bisa dibuka ({e}). "
                           "Ketik path foldernya manual aja.")
    if not path:
        return gr.skip(), gr.skip()
    return path.replace("/", "\\"), f"Folder dipilih: {path}"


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
        yield "Isi dulu Folder project.", "", kosong
        return
    terakhir = ""
    for teks in _stream_cmd(["select", folder]):
        terakhir = teks
        yield teks, "", kosong
    daftar, pilihan = _daftar_kandidat(folder)
    yield terakhir, daftar, gr.CheckboxGroup(choices=pilihan, value=[])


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

        gr.Markdown("## 3. Pilih segmen")
        btn_select = gr.Button("Cari Kandidat Segmen (select)")
        daftar = gr.Textbox(label="Daftar kandidat + alasan skor", lines=10)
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
            btn_guide = gr.Button("Buat Panduan CapCut (guide)")

        gr.Markdown("## 5. Cek dan kemas")
        with gr.Row():
            btn_check = gr.Button("Cek Kepatuhan (check)")
            btn_pack = gr.Button("Buat Paket Pengajuan (pack)")
        laporan = gr.Textbox(label="Laporan kepatuhan / panduan edit",
                             lines=12)

        btn_pilih.click(pilih_folder, [], [folder, status])
        btn_up_yaml.click(pakai_upload_yaml, [folder, up_yaml],
                          [status, yaml_box])
        btn_up_brief.click(pakai_upload_brief, [folder, up_brief],
                           [status, brief_box])
        btn_baru.click(buat_baru, [folder, nama], [status])
        btn_muat.click(muat, [folder],
                       [status, yaml_box, brief_box, ringkasan,
                        source_url_box, asset_url_box])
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
        btn_select.click(cari_kandidat, [folder], [status, daftar, centang])
        btn_approve.click(setujui, [folder, centang], [status])
        btn_build.click(render_klip, [folder, mode_caption], [status])
        btn_guide.click(buat_panduan, [folder], [status, laporan])
        btn_check.click(cek_kepatuhan, [folder], [status, laporan])
        btn_pack.click(buat_paket, [folder], [status])
    return demo


if __name__ == "__main__":
    build_ui().queue().launch(
        server_name="127.0.0.1", server_port=7860, inbrowser=True)
