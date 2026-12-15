import json
import os
import tempfile
import unittest
from pathlib import Path

import yaml

import project_app
import project_manifest
import segment_selector


class TestManualCampaignForm(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="clippro-form-test-")
        self.folder = Path(self.tmp.name) / "ozzaskin"

    def tearDown(self):
        self.tmp.cleanup()

    def test_form_creates_ozzaskin_v2_with_three_material_roles(self):
        momen = [f"Momen {index}" for index in range(1, 10)]
        form = {
            "nama_campaign": "Ozzaskin",
            "url_clippo": "https://app.clippo.id/campaigns/ozzaskin",
            "brand_kategori": "kecantikan",
            "platform": ["tiktok", "instagram", "youtube"],
            "bahasa": "id",
            "tanggal_mulai": "2026-12-20",
            "bayaran_jenis": "cpm",
            "bayaran_nilai": "Rp1.000.000",
            "klaim_maks_views": "1.000.000 views",
            "sisa_budget_persen": "0,5%",
            "produk_nama": "Ozzaskin Sunscreen",
            "produk_alias": ["Ozzaskin"],
            "posisi_produk": "akhir",
            "produk_masuk_maks_detik": 30,
            "durasi_produk_maks": 60,
            "hard_selling": "dilarang",
            "produk_wajib_dibahas": True,
            "produk_wajib_tampil": True,
            "durasi_min": 30,
            "durasi_maks": 60,
            "hook_wajib_persis": "Kulit terasa lebih nyaman",
            "hook_alternatif": ["Coba Ozzaskin", "Kulit jadi nyaman"],
            "momen_wajib": momen,
            "do": ["Tunjukkan produk"],
            "dont": ["Overclaim"],
            "larangan_kode": ["overclaim", "brand_lain_tampil"],
            "hashtags": ["#Ozzaskin"],
            "tags": ["@Ozzaskin"],
            "bahan": [
                {"nama": "Hook", "peran": "hook", "jenis": "drive_file",
                 "url": "https://drive.example/hook", "wajib": True,
                 "cara_pakai": "aset_utuh"},
                {"nama": "Footage", "peran": "footage_wajib",
                 "jenis": "zodia_folder", "url": "https://zodia.example/s/1",
                 "wajib": True, "cara_pakai": "transkrip_dan_pilih_segmen"},
                {"nama": "Produk akhir", "peran": "produk_akhir",
                 "jenis": "file_langsung", "url": "https://example.com/produk.mp4",
                 "wajib": False, "cara_pakai": "aset_utuh"},
            ],
            "min_followers": "10.000",
            "min_views": "1.000.000 views",
            "min_like_rate_persen": "0,5%",
            "retensi_hari": 30,
            "perlu_cek_manual": ["Cek skor like rate"],
            "teks_brief": "Tampilkan produk di akhir.",
        }
        result = project_app.buat_project_dari_form(self.folder, form)
        data = yaml.safe_load(
            (self.folder / "project.yaml").read_text(encoding="utf-8"))

        self.assertEqual(data["versi_skema"], 2)
        self.assertEqual(data["produk"]["posisi"], "akhir")
        self.assertEqual(data["hook"]["wajib_persis"],
                         "Kulit terasa lebih nyaman")
        self.assertEqual(len(data["aturan"]["momen_wajib"]), 9)
        self.assertEqual(len(data["bahan"]), 3)
        roles = {item["peran"] for item in data["bahan"]}
        self.assertIn("hook", roles)
        self.assertIn("footage_wajib", roles)
        self.assertIn("produk_akhir", roles)
        self.assertEqual(data["campaign"]["bayaran"]["nilai"], 1000000)
        self.assertEqual(data["syarat_submit"]["min_views"], 1000000)
        self.assertTrue((self.folder / "brief.txt").exists())
        self.assertTrue((self.folder / "ringkasan-clippo.md").exists())
        manifest = project_manifest.muat_manifest(
            self.folder / "project.yaml")
        warnings = project_manifest.validasi_manifest(
            manifest, data)
        self.assertIsInstance(warnings, list)

    def test_load_edit_save_preserves_other_fields(self):
        self.folder.mkdir(parents=True)
        existing = {
            "versi_skema": 2,
            "nama": "Campaign Lama",
            "field_kustom": {"tetap": True},
            "campaign": {
                "nama": "Campaign Lama",
                "platform": ["tiktok"],
                "bahasa": "id",
                "kategori": "lama",
                "unknown_campaign_field": "jangan hilang",
            },
            "produk": {"nama": "Produk Lama", "unknown_produk_field": 123},
            "bahan": [],
            "aturan": {},
            "posting": {},
            "syarat_submit": {},
            "brief": {"teks": "Brief lama", "custom": "tetap"},
            "perlu_cek_manual": [],
        }
        (self.folder / "project.yaml").write_text(
            yaml.safe_dump(existing, allow_unicode=True, sort_keys=False),
            encoding="utf-8")

        form = project_app.muat_project_ke_form(self.folder)
        form["nama_campaign"] = "Campaign Baru"
        form["brand_kategori"] = "baru"
        result = project_app.buat_project_dari_form(self.folder, form)
        data = result["data"]

        self.assertEqual(data["field_kustom"], {"tetap": True})
        self.assertEqual(data["campaign"]["unknown_campaign_field"],
                         "jangan hilang")
        self.assertEqual(data["produk"]["unknown_produk_field"], 123)
        self.assertEqual(data["brief"]["custom"], "tetap")
        self.assertEqual(data["nama"], "Campaign Baru")
        self.assertEqual(data["campaign"]["nama"], "Campaign Baru")

    def test_dataframe_rows_map_into_bahan_form_data(self):
        rows = [[
            "Footage Ozzaskin", "footage_wajib", "zodia_folder",
            "https://zodia.example/s/1", "", "ya",
            "transkrip_dan_pilih_segmen", "campaign", "Pemakaian",
            "Kulit nyaman", "Jangan diedit",
        ]]
        bahan = project_app._baris_bahan_ui(rows)
        form = {
            "nama_campaign": "Ozzaskin",
            "platform": ["tiktok"],
            "durasi_min": 30,
            "durasi_maks": 60,
            "bahan": bahan,
        }
        data = project_app.bangun_project_dari_form(form)

        self.assertEqual(len(data["bahan"]), 1)
        item = data["bahan"][0]
        self.assertEqual(item["nama"], "Footage Ozzaskin")
        self.assertEqual(item["peran"], "footage_wajib")
        self.assertEqual(item["jenis"], "zodia_folder")
        self.assertTrue(item["wajib"])
        self.assertEqual(item["key_message"], "Kulit nyaman")

    def test_structured_load_fills_all_visible_fields(self):
        self.folder.mkdir(parents=True)
        data = {
            "versi_skema": 2,
            "nama": "Ozzaskin",
            "campaign": {
                "nama": "Ozzaskin",
                "brand": "Ozzaskin Beauty",
                "kategori": "kecantikan",
                "platform": ["tiktok", "instagram"],
                "bahasa": "id",
                "url": "https://app.clippo.id/campaigns/ozza",
                "mulai": "2026-12-20",
                "bayaran": {"jenis": "cpm", "nilai": "Rp1.000.000",
                            "klaim_maks_views": 1000000,
                            "sisa_budget_persen": 0.5},
                "durasi_detik": {"min": 30, "maks": 60},
                "kualitas": {"resolusi_min": "1080p", "rasio": "9:16",
                             "subtitle": True, "watermark_logo": True},
                "ai_editing": "dilarang",
                "keranjang_kuning": True,
                "keranjang_kuning_min_hari": 7,
                "cta": "Belanja sekarang",
                "spark_code": "SPARK1",
                "qr_wajib": True,
            },
            "produk": {"nama": "Sunscreen", "posisi": "akhir",
                       "masuk_maks_detik": 30, "hard_selling": "dilarang"},
            "hook": {"wajib_persis": "Kulit nyaman",
                     "alternatif": ["Coba sekarang"]},
            "bahan": [{"id": "B01", "nama": "Hook", "peran": "hook",
                       "jenis": "lokal", "url": "", "path": "/tmp/hook.mp4",
                       "wajib": True, "cara_pakai": "aset_utuh",
                       "angle": "Hook", "key_message": "Nyaman",
                       "catatan": "Utama"}],
            "aturan": {"momen_wajib": ["Momen 1"], "do": ["Do"],
                       "dont": ["Dont"], "larangan": [],
                       "angle": "Pemakaian", "key_message": "Nyaman",
                       "persona_catatan": "Wanita dewasa"},
            "posting": {"hashtags": ["#Ozzaskin"], "tags": ["@Ozzaskin"]},
            "syarat_submit": {"min_followers": 10000,
                              "min_views": 1000000,
                              "min_like_rate_persen": 0.5,
                              "retensi_hari": 30},
            "brief": {"teks": "Brief Ozzaskin"},
            "perlu_cek_manual": [],
        }
        (self.folder / "project.yaml").write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False),
            encoding="utf-8")

        form = project_app.muat_project_ke_form(self.folder)
        self.assertEqual(form["nama_campaign"], "Ozzaskin")
        self.assertEqual(form["brand"], "Ozzaskin Beauty")
        self.assertEqual(form["platform"], ["tiktok", "instagram"])
        self.assertEqual(form["durasi_maks"], 60)
        self.assertEqual(form["hook_wajib_persis"], "Kulit nyaman")
        self.assertEqual(form["momen_wajib"], ["Momen 1"])
        self.assertEqual(form["_aturan_lanjutan"]["angle"], "Pemakaian")
        self.assertEqual(form["bahan"][0]["path"], "/tmp/hook.mp4")

    def test_validator_catches_required_material_without_location(self):
        form = {
            "nama_campaign": "Test",
            "platform": ["tiktok"],
            "durasi_min": 30,
            "durasi_maks": 60,
            "bahan": [{
                "nama": "Footage wajib",
                "peran": "footage_wajib",
                "jenis": "lokal",
                "wajib": True,
                "url": "",
                "path": "",
            }],
        }
        result = project_app.buat_project_dari_form(self.folder, form)
        codes = {warning["kode"] for warning in result["warnings"]}
        self.assertIn("bahan_wajib_tanpa_lokasi", codes)


class TestCampaignSave(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="clippro-app-test-")
        self.folder = Path(self.tmp.name) / "campaign"

    def tearDown(self):
        self.tmp.cleanup()

    def test_saves_brief_and_source_together(self):
        brief = "Platforms: TikTok & Instagram\nWajib bahas produk di akhir."
        url = "https://www.youtube.com/watch?v=example"

        status, yaml_text = project_app.simpan_campaign(
            str(self.folder), "Campaign Tes", url, "", brief, "")

        data = yaml.safe_load(yaml_text)
        self.assertIn("Berhasil disimpan", status)
        self.assertEqual((self.folder / "brief.txt").read_text(
            encoding="utf-8"), brief)
        self.assertEqual(data["sumber"][0]["url"], url)
        self.assertEqual(data["platform"], ["tiktok", "instagram"])
        self.assertEqual(data["brief"]["file"], "brief.txt")
        self.assertEqual(
            yaml.safe_load((self.folder / "project.yaml").read_text(
                encoding="utf-8")), data)

    def test_updates_source_and_preserves_existing_campaign_fields(self):
        existing = (
            'nama: "Campaign Lama"\n'
            "platform: [tiktok, instagram]\n"
            "sumber:\n"
            '  - nama: "Podcast"\n'
            '    url: "https://example.com/old.mp4"\n'
            "posting:\n"
            '  hashtags: ["#tetap"]\n'
            "aset: []\n"
        )

        status, yaml_text = project_app.simpan_campaign(
            str(self.folder), "", "https://example.com/new.mp4",
            "", "Brief baru", existing)

        data = yaml.safe_load(yaml_text)
        self.assertIn("Berhasil disimpan", status)
        self.assertEqual(data["nama"], "Campaign Lama")
        self.assertEqual(data["platform"], ["tiktok", "instagram"])
        self.assertEqual(data["sumber"][0]["url"],
                         "https://example.com/new.mp4")
        self.assertEqual(data["posting"]["hashtags"], ["#tetap"])

    def test_saves_multiple_sources_as_separate_entries(self):
        links = (
            "https://example.com/podcast.mp4\n"
            "https://drive.google.com/file/d/example/view"
        )

        status, yaml_text = project_app.simpan_campaign(
            str(self.folder), "Campaign Tes", links, "",
            "Brief lengkap", "")

        data = yaml.safe_load(yaml_text)
        self.assertIn("Berhasil disimpan", status)
        self.assertEqual(
            [item["url"] for item in data["sumber"]],
            ["https://example.com/podcast.mp4",
             "https://drive.google.com/file/d/example/view"])
        self.assertEqual(
            [item["nama"] for item in data["sumber"]],
            ["Video 1", "Video 2"])

    def test_saves_campaign_assets_separately_from_video_sources(self):
        source = "Podcast | https://www.youtube.com/watch?v=example"
        assets = (
            "Footage wajib produk | "
            "https://zodia.mybati.co.id/index.php/s/example\n"
            "HOOK NIKEN | "
            "https://drive.google.com/drive/folders/example"
        )

        status, yaml_text = project_app.simpan_campaign(
            str(self.folder), "Campaign Tes", source, assets,
            "Platforms: TikTok & Instagram", "")

        data = yaml.safe_load(yaml_text)
        self.assertIn("Berhasil disimpan", status)
        self.assertEqual(len(data["sumber"]), 1)
        self.assertEqual(data["sumber"][0]["nama"], "Podcast")
        self.assertEqual(data["sumber"][0]["url"],
                         "https://www.youtube.com/watch?v=example")
        self.assertEqual(
            [(item["nama"], item["url"]) for item in data["aset"]],
            [
                ("Footage wajib produk",
                 "https://zodia.mybati.co.id/index.php/s/example"),
                ("HOOK NIKEN",
                 "https://drive.google.com/drive/folders/example"),
            ])

    def test_rejects_thumbnail_link_without_writing_files(self):
        status, _ = project_app.simpan_campaign(
            str(self.folder), "Campaign Tes",
            "https://i.ytimg.com/vi/example/hqdefault.jpg",
            "", "Brief lengkap", "")

        self.assertIn("thumbnail", status.lower())
        self.assertFalse((self.folder / "project.yaml").exists())
        self.assertFalse((self.folder / "brief.txt").exists())

    def test_add_link_button_appends_a_new_line(self):
        self.assertEqual(
            project_app.tambah_link_sumber("https://example.com/one"),
            "https://example.com/one\n")

    def test_loads_all_video_sources_into_form_value(self):
        self.folder.mkdir(parents=True)
        (self.folder / "project.yaml").write_text(
            'nama: "Campaign Tes"\nsumber:\n'
            '  - nama: "Video"\n'
            '    url: "https://example.com/video-one.mp4"\n'
            '  - nama: "Footage"\n'
            '    url: "https://example.com/video-two.mp4"\n'
            "aset:\n"
            '  - nama: "HOOK"\n'
            '    url: "https://example.com/hook"\n',
            encoding="utf-8")

        result = project_app.muat(str(self.folder))

        self.assertEqual(
            result[4],
            "Video | https://example.com/video-one.mp4\n"
            "Footage | https://example.com/video-two.mp4")
        self.assertEqual(result[5], "HOOK | https://example.com/hook")


class TestTranscriptEditor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="clippro-editor-test-")
        self.folder = Path(self.tmp.name) / "campaign"
        (self.folder / "bahan").mkdir(parents=True)
        (self.folder / "transkrip").mkdir()
        (self.folder / "bahan" / "video.mp4").write_bytes(b"")
        self.cache = self.folder / "transkrip" / "video.json"
        self.segs = [{
            "start": 0.0, "end": 10.0, "text": "protobomin notrimom",
            "words": [
                {"word": "protobomin", "start": 1.0, "end": 4.0},
                {"word": "notrimom", "start": 4.0, "end": 8.0},
            ],
        }]
        self.cache.write_text(
            "\ufeff" + json.dumps(self.segs), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_saran_kata_tidak_dikenal_dan_simpan_menyisakan_kandidat(self):
        kandidat = self.folder / "kandidat-segmen.json"
        kandidat.write_text('[{"id": "S01"}]', encoding="utf-8")
        timestamp = kandidat.stat().st_mtime_ns
        os.utime(self.cache, ns=(timestamp, timestamp))
        status, rows, unknown, _ = project_app.muat_editor_transkrip(
            str(self.folder), "video.mp4")
        self.assertIn("dimuat", status)
        self.assertIn("protobomin", unknown)

        rows[0][2] = "protabumin nutrimom"
        status, _, _, warning = project_app.simpan_editor_transkrip(
            str(self.folder), "video.mp4", rows)
        self.assertIn("jalankan ulang select", status)
        self.assertIn("basi", warning)
        self.assertEqual(kandidat.read_text(encoding="utf-8"), '[{"id": "S01"}]')
        self.assertIn("jalankan ulang select",
                      (self.folder / "transkrip-edit.log").read_text(
                          encoding="utf-8"))
        self.assertTrue(
            (self.folder / ".kandidat-transkrip-basi").exists())
        raw = self.cache.read_bytes()
        self.assertFalse(raw.startswith(b"\xef\xbb\xbf"))
        saved = __import__("json").loads(raw.decode("utf-8"))
        self.assertEqual(saved[0]["text"], "protabumin nutrimom")
        self.assertEqual(
            [(w["start"], w["end"]) for w in saved[0]["words"]],
            [(1.0, 4.0), (4.0, 8.0)])

    def test_global_replace_mengganti_semua_segmen_dan_kata(self):
        self.segs.append({
            "start": 10.0, "end": 20.0, "text": "protobomin lagi",
            "words": [
                {"word": "protobomin", "start": 11.0, "end": 14.0},
                {"word": "lagi", "start": 14.0, "end": 18.0},
            ],
        })
        self.cache.write_text(json.dumps(self.segs), encoding="utf-8")
        rows = [
            ["0", "10", "protobomin notrimom"],
            ["10", "20", "protobomin lagi"],
        ]
        result = project_app.ganti_transkrip_global(
            str(self.folder), "video.mp4", rows, "protobomin", "protabumin")
        self.assertIn("2 penggantian", result[0])
        saved = json.loads(self.cache.read_text(encoding="utf-8"))
        self.assertEqual(saved[0]["words"][0]["word"], "protabumin")
        self.assertEqual(saved[1]["words"][0]["word"], "protabumin")
        self.assertEqual(saved[1]["text"], "protabumin lagi")


if __name__ == "__main__":
    unittest.main()
