"""CLI mode project Clippo untuk clip-pro.

Pemakaian:
    python3 project.py init <folder> --nama "Nama Campaign"
    python3 project.py fetch <folder-project>
    python3 project.py analyze <folder-project>
    python3 project.py transcribe <folder-project>
    python3 project.py select <folder-project>
    python3 project.py approve <folder-project> S01,S03
    python3 project.py build <folder-project> [--caption|--tanpa-caption]
    python3 project.py export-pieces <folder-project>
    python3 project.py check <folder-project>
    python3 project.py pack <folder-project>
    python3 project.py guide <folder-project>

Alur: init -> isi project.yaml + brief.txt -> fetch (unduh semua
sumber multi-jenis) -> analyze (brief jadi aturan.json +
ringkasan-brief.md untuk diperiksa operator sebelum produksi) ->
transcribe (cache semua bahan; cache lama dipertahankan) -> edit/validasi
transkrip di UI -> select (kandidat segmen dinilai pakai aturan brief) -> approve
(operator memilih segmen) -> build (render klip 9:16, caption
opsional) -> check (kepatuhan vs brief) -> pack (paket pengajuan
Clippo: caption + daftar URL per batch maks 10). Alternatif render:
guide (panduan edit manual berupa teks, buat potong sendiri di
CapCut) bisa dibuat kapan pun setelah approve.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import yaml

import brief_analyzer
import fetch_sources
import project_manifest

# Windows: konsol/pipe bawaan berkode cp1252 — print berisi emoji di
# pipeline lama (clipforge dkk.) akan crash UnicodeEncodeError.
# Paksa stdout/stderr ke UTF-8 sejak awal.
for _aliran in (sys.stdout, sys.stderr):
    try:
        _aliran.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


def cmd_init(args) -> int:
    target = project_manifest.buat_template(args.folder, args.nama)
    m = project_manifest.muat_manifest(target)
    m.siapkan_folder()
    print(f"Project dibuat: {target}")
    print("Isi project.yaml (sumber, hashtag, produk) dan brief.txt, "
          "lalu jalankan: fetch, analyze")
    return 0


def cmd_fetch(args) -> int:
    m = project_manifest.muat_manifest(Path(args.folder) / "project.yaml")
    hasil = fetch_sources.unduh_semua(m, force=bool(getattr(args, "force", False)))
    log = m.folder / "sumber.json"
    log.write_text(json.dumps(hasil, indent=2, ensure_ascii=False),
                   encoding="utf-8")
    berhasil = [h for h in hasil if not h.get("error")]
    gagal = [h for h in hasil if h.get("error")]
    print(f"\nFetch selesai: {len(berhasil)} berhasil, {len(gagal)} gagal. "
          f"Log: {log}")
    for h in hasil:
        if h.get("error"):
            print(f"  [{h['jenis']}] {h['nama']} -> GAGAL: {h['error']}")
        else:
            print(f"  [{h['jenis']}] {h['nama']} -> {h['file']}")
    return 1 if gagal else 0


def cmd_analyze(args) -> int:
    m = project_manifest.muat_manifest(Path(args.folder) / "project.yaml")
    teks = ""
    if m.brief_file:
        p = m.folder / m.brief_file
        if p.exists():
            teks = p.read_text(encoding="utf-8")
    if not teks and (m.folder / "brief.txt").exists():
        teks = (m.folder / "brief.txt").read_text(encoding="utf-8")
    if not teks.strip():
        print("Brief kosong: isi brief.txt (atau brief.url di manifest "
              "lalu jalankan fetch dulu).", file=sys.stderr)
        return 1
    aturan = brief_analyzer.analisa_brief(teks, pakai_gemini=not args.tanpa_gemini)
    # Isi field skema v2 dari brief hanya bila field manual masih kosong.
    yaml_path = m.folder / "project.yaml"
    try:
        import yaml
        raw = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
        raw = project_manifest.isi_skema_v2_dari_brief(
            raw if isinstance(raw, dict) else {}, teks)
        yaml_path.write_text(
            yaml.safe_dump(raw, allow_unicode=True, sort_keys=False,
                           default_flow_style=False),
            encoding="utf-8")
    except (OSError, yaml.YAMLError) as e:
        print(f"Peringatan: skema v2 tidak diperbarui dari brief: {e}",
              file=sys.stderr)
    # Hashtag/tag/produk dari manifest melengkapi yang ada di brief
    aturan["hashtags"] = sorted(set(aturan.get("hashtags", []) + m.hashtags))
    aturan["tags"] = sorted(set(aturan.get("tags", []) + m.tags))
    if m.produk.nama:
        aturan["produk"] = {"nama": m.produk.nama, "link": m.produk.link,
                            "wajib_disebut": m.produk.wajib_disebut}
    p_json, p_md = brief_analyzer.tulis_hasil(aturan, m.folder, m.nama)
    print(f"Aturan: {p_json}")
    print(f"Ringkasan untuk diperiksa: {p_md}")
    if aturan.get("gemini"):
        print(f"Gemini ({aturan.get('gemini_model', '?')}): angle wajib, "
              "keyword persona, tujuan & CTA terekstrak — ikut menilai "
              "segmen di perintah select.")
    elif aturan.get("gemini_error"):
        print(f"Gemini gagal (analisa pola tetap jalan): "
              f"{aturan['gemini_error']}")
    for w in aturan.get("peringatan", []):
        print(f"PERINGATAN [{w['level']}]: {w['pesan']}")
    return 0


def cmd_transcribe(args) -> int:
    import segment_selector
    baru, dilewati = segment_selector.transkrip_semua(Path(args.folder))
    print(f"Transkrip selesai: {baru} bahan ditranskrip, "
          f"{dilewati} cache dipakai/tidak berubah.")
    return 0


def cmd_select(args) -> int:
    import segment_selector
    kandidat = segment_selector.pilih_kandidat(Path(args.folder))
    print(f"{len(kandidat)} kandidat segmen -> "
          f"{args.folder}/kandidat-segmen.md")
    for k in kandidat:
        print(f"  {k['id']} skor {k['skor']} | {k['file']} "
              f"{k['mulai']}–{k['selesai']} ({k['durasi']} dtk)")
    return 0


def cmd_approve(args) -> int:
    import segment_selector
    ids = []
    for mentah in args.ids:
        ids.extend(i.strip() for i in mentah.split(",") if i.strip())
    terpilih = segment_selector.setujui(Path(args.folder), ids)
    print(f"{len(terpilih)} segmen disetujui -> "
          f"{args.folder}/segmen-terpilih.json")
    return 0


def cmd_build(args) -> int:
    import assembler
    override = None
    if args.caption:
        override = True
    elif args.tanpa_caption:
        override = False
    entries, gagal = assembler.build(Path(args.folder), caption_override=override)
    print(f"{len(entries)} klip terender -> {args.folder}/output/")
    for g in gagal:
        print(f"  GAGAL: {g}")
    return 1 if gagal and not entries else 0


def cmd_check(args) -> int:
    import compliance
    laporan = compliance.cek_project(Path(args.folder))
    for c in laporan["catatan_operator"]:
        print(f"CATATAN OPERATOR [{c['level']}]: {c['pesan']}")
    for k in laporan["klip"]:
        print(f"  Klip {k['id']}: {k['status']}")
    print(f"Laporan: {args.folder}/laporan-kepatuhan.md")
    return 0


def cmd_pack(args) -> int:
    import submission
    info = submission.buat_paket(Path(args.folder))
    print(f"Paket pengajuan: {info['folder']} "
          f"({info['jumlah_klip']} klip, {info['jumlah_batch']} batch)")
    return 0


def cmd_guide(args) -> int:
    import guide
    out = guide.buat_panduan(Path(args.folder))
    print(f"Panduan edit manual: {out}")
    return 0


def cmd_import_clippo(args) -> int:
    import clippo_import
    try:
        if not args.folder:
            raise clippo_import.ClippoImportError(
                "Folder project wajib diberikan: "
                "python project.py import-clippo <url> <folder>")
        if args.from_html:
            raw = Path(args.from_html).read_text(
                encoding="utf-8", errors="replace")
            source = raw
            url = args.url or ""
        elif args.from_text:
            raw = Path(args.from_text).read_text(
                encoding="utf-8", errors="replace")
            source = raw
            url = args.url or ""
        else:
            url = args.url
            if not url:
                raise clippo_import.ClippoImportError(
                    "URL campaign diperlukan bila tidak memakai "
                    "--from-html atau --from-text.")
            source = clippo_import.dari_url(url)
        data = clippo_import.parse_campaign_text(source, campaign_url=url)
        output = clippo_import.impor_ke_folder(data, args.folder)
    except (clippo_import.ClippoImportError, OSError, ValueError) as exc:
        print(f"IMPOR CLIPPO GAGAL: {exc}", file=sys.stderr)
        return 1

    print(f"Project diimpor ke: {output['folder']}")
    print(f"Manifest: {output['project_yaml']}")
    print(f"Brief: {output['brief']}")
    print(f"Ringkasan untuk diperiksa: {output['ringkasan']}")
    print("Belum ada fetch/unduhan bahan; hasil hanya dibuat untuk "
          "pemeriksaan operator.")

    folder = Path(args.folder)
    try:
        m = project_manifest.muat_manifest(folder / "project.yaml")
        raw = __import__("yaml").safe_load(
            (folder / "project.yaml").read_text(encoding="utf-8"))
        warnings = project_manifest.validasi_manifest(m, raw)
    except Exception as exc:
        print(f"Validasi otomatis gagal: {exc}", file=sys.stderr)
        return 1
    keras = [w for w in warnings if w["level"] == "keras"]
    peringatan = [w for w in warnings if w["level"] != "keras"]
    for w in keras:
        print(f"PERINGATAN KERAS [{w['kode']}]: {w['pesan']}")
    for w in peringatan:
        print(f"PERINGATAN [{w['kode']}]: {w['pesan']}")
    print(f"Validasi otomatis: {len(keras)} peringatan keras, "
          f"{len(peringatan)} peringatan.")
    return 1 if keras else 0


def cmd_form_template(args) -> int:
    import project_app
    folder = Path(args.folder)
    folder.mkdir(parents=True, exist_ok=True)
    form = project_app.muat_project_ke_form(folder) if (
        folder / "project.yaml"
    ).exists() else {
        "nama_campaign": "",
        "url_clippo": "",
        "brand_kategori": "",
        "platform": ["tiktok"],
        "bahasa": "id",
        "tanggal_mulai": "",
        "bayaran_jenis": "",
        "bayaran_nilai": "",
        "klaim_maks_views": None,
        "sisa_budget_persen": None,
        "produk_nama": "",
        "produk_alias": [],
        "posisi_produk": "bebas",
        "produk_masuk_maks_detik": None,
        "produk_durasi_min": None,
        "produk_durasi_maks": None,
        "hard_selling": "bebas",
        "durasi_min": None,
        "durasi_maks": None,
        "hook_wajib_persis": "",
        "hook_alternatif": [],
        "do": [],
        "dont": [],
        "larangan_kode": [],
        "momen_wajib": [],
        "bahan": [],
        "hashtags": [],
        "tags": [],
        "min_followers": None,
        "min_views": None,
        "min_like_rate_persen": None,
        "retensi_hari": None,
        "perlu_cek_manual": [],
        "teks_brief": "",
    }
    target = folder / "form-campaign.json"
    target.write_text(
        json.dumps(form, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"Template form: {target}")
    return 0


def cmd_save_form(args) -> int:
    import project_app
    json_path = Path(args.json)
    if not json_path.exists():
        print(f"File JSON form tidak ditemukan: {json_path}", file=sys.stderr)
        return 1
    try:
        form = json.loads(json_path.read_text(encoding="utf-8"))
        result = project_app.buat_project_dari_form(args.folder, form)
    except (OSError, json.JSONDecodeError, ValueError, yaml.YAMLError) as exc:
        print(f"SIMPAN FORM GAGAL: {exc}", file=sys.stderr)
        return 1
    keras = result["peringatan_keras"]
    print(f"Project dibuat: {result['project_yaml']}")
    print(f"Brief: {result['brief']}")
    print(f"Ringkasan: {result['ringkasan']}")
    print(f"Validasi otomatis: {len(keras)} peringatan keras.")
    for warning in keras:
        print(
            f"PERINGATAN KERAS [{warning['kode']}]: {warning['pesan']}",
        )
    return 1 if keras else 0


def cmd_validate(args) -> int:
    folder = Path(args.folder)
    yaml_path = folder / "project.yaml"
    if not yaml_path.exists():
        print(f"project.yaml tidak ditemukan: {yaml_path}", file=sys.stderr)
        return 1
    try:
        m = project_manifest.muat_manifest(yaml_path)
        import yaml
        data = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
        hasil = project_manifest.validasi_manifest(m, data)
    except (OSError, yaml.YAMLError, ValueError) as e:
        print(f"VALIDASI GAGAL: {e}", file=sys.stderr)
        return 1
    keras = [x for x in hasil if x["level"] == "keras"]
    peringatan = [x for x in hasil if x["level"] != "keras"]
    if keras:
        for x in keras:
            print(f"PERINGATAN KERAS [{x['kode']}]: {x['pesan']}")
    if peringatan:
        for x in peringatan:
            print(f"PERINGATAN [{x['kode']}]: {x['pesan']}")
    if not hasil:
        print("VALIDASI OK: manifest project memenuhi skema v2.")
    print(f"Ringkasan: {len(keras)} peringatan keras, "
          f"{len(peringatan)} peringatan.")
    return 1 if keras else 0


def cmd_export_pieces(args) -> int:
    import piece_exporter
    try:
        only_ids = None
        if getattr(args, "only", None):
            only_ids = [x.strip() for x in args.only.split(",") if x.strip()]
        hasil = piece_exporter.ekspor_potongan(
            Path(args.folder), only_ids=only_ids)
    except (FileNotFoundError, ValueError) as e:
        print(str(e), file=sys.stderr)
        return 1
    print(f"{hasil['berhasil']} potongan berhasil, "
          f"{hasil['gagal']} gagal -> {hasil['folder']}")
    for pesan in hasil["daftar_gagal"]:
        print(f"  GAGAL: {pesan}")
    print(f"Catatan: {hasil['folder']}/potongan.md")
    print(f"Manifest: {hasil['manifest']}")
    return 1 if hasil["gagal"] and not hasil["berhasil"] else 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Mode project Clippo — clip-pro")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="Buat project baru dari template")
    p.add_argument("folder")
    p.add_argument("--nama", required=True)
    p.set_defaults(fn=cmd_init)

    p = sub.add_parser("fetch", help="Unduh semua sumber project")
    p.add_argument("folder")
    p.add_argument("--force", action="store_true",
                   help="Unduh ulang meskipun hasil lama sudah ada")
    p.set_defaults(fn=cmd_fetch)

    p = sub.add_parser("analyze", help="Analisa brief jadi aturan terstruktur")
    p.add_argument("folder")
    p.add_argument("--tanpa-gemini", action="store_true")
    p.set_defaults(fn=cmd_analyze)

    p = sub.add_parser("transcribe", help="Transkrip bahan ke cache tanpa "
                       "memilih kandidat")
    p.add_argument("folder")
    p.set_defaults(fn=cmd_transcribe)

    p = sub.add_parser("select", help="Pilih kandidat segmen dari bahan "
                                      "berdasarkan aturan brief")
    p.add_argument("folder")
    p.set_defaults(fn=cmd_select)

    p = sub.add_parser("approve", help="Setujui kandidat segmen (operator)")
    p.add_argument("folder")
    p.add_argument("ids", nargs="+", help="Id kandidat, mis. S01,S03")
    p.set_defaults(fn=cmd_approve)

    p = sub.add_parser("build", help="Render segmen terpilih jadi klip 9:16")
    p.add_argument("folder")
    grup = p.add_mutually_exclusive_group()
    grup.add_argument("--caption", action="store_true",
                      help="Paksa caption nyala (override project.yaml)")
    grup.add_argument("--tanpa-caption", action="store_true",
                      help="Paksa caption mati (override project.yaml)")
    p.set_defaults(fn=cmd_build)

    p = sub.add_parser("check", help="Cek kepatuhan klip terhadap brief")
    p.add_argument("folder")
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser("pack", help="Buat paket pengajuan Clippo")
    p.add_argument("folder")
    p.set_defaults(fn=cmd_pack)

    p = sub.add_parser("guide", help="Buat panduan edit manual (teks) "
                                     "untuk potong sendiri di CapCut")
    p.add_argument("folder")
    p.set_defaults(fn=cmd_guide)

    p = sub.add_parser(
        "form-template",
        help="Buat template JSON untuk form manual campaign")
    p.add_argument("folder")
    p.set_defaults(fn=cmd_form_template)

    p = sub.add_parser(
        "save-form",
        help="Simpan project dari JSON form manual campaign")
    p.add_argument("folder")
    p.add_argument("--json", required=True, metavar="FILE",
                   help="File JSON hasil form campaign")
    p.set_defaults(fn=cmd_save_form)

    p = sub.add_parser(
        "validate",
        help="Validasi project.yaml v2 dan kompatibilitas skema lama")
    p.add_argument("folder")
    p.set_defaults(fn=cmd_validate)

    p = sub.add_parser(
        "export-pieces",
        help="Ekspor potongan terpisah tanpa crop/reframe/subtitle")
    p.add_argument("folder")
    p.add_argument(
        "--only",
        help="Ekspor hanya id segmen terpilih, dipisahkan koma (mis. S07,S08)")
    p.set_defaults(fn=cmd_export_pieces)

    p = sub.add_parser(
        "import-clippo",
        help="Impor halaman campaign Clippo menjadi project.yaml v2")
    p.add_argument("url", nargs="?")
    p.add_argument("folder", nargs="?")
    source = p.add_mutually_exclusive_group()
    source.add_argument("--from-html", metavar="FILE",
                        help="Parse HTML yang disimpan dari halaman campaign")
    source.add_argument("--from-text", metavar="FILE",
                        help="Parse teks/paste yang disimpan dari halaman campaign")
    p.set_defaults(fn=cmd_import_clippo)

    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
