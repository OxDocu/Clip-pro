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
            "perlu_cek_manual": [],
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
        self.assertEqual(warnings, [])

    def test_empty_free_brief_generates_structured_brief(self):
        form = {
            "nama_campaign": "Ozzaskin",
            "brand": "Ozzaskin",
            "platform": ["tiktok"],
            "produk_nama": "Sunscreen",
            "posisi_produk": "akhir",
            "durasi_produk_min": 6,
            "durasi_produk_maks": 10,
            "durasi_min": 30,
            "durasi_maks": 60,
            "hook_wajib_persis": "Kulit nyaman",
            "hook_alternatif": ["Coba Ozzaskin"],
            "do": ["Tunjukkan produk"],
            "dont": ["Overclaim"],
            "larangan_kode": ["overclaim"],
            "momen_wajib": ["Product shot"],
            "hashtags": ["#Ozzaskin"],
            "tags": ["@ozzaskin"],
            "bahan": [
                {"nama": "Hook Niken", "peran": "hook", "jenis": "drive_folder",
                 "url": "https://drive.example/hook", "wajib": True},
            ],
            "min_followers": 1000,
            "min_views": "10000",
            "teks_brief": "",
        }

        project_app.buat_project_dari_form(self.folder, form)

        brief = (self.folder / "brief.txt").read_text(encoding="utf-8")
        self.assertGreater(len(brief.strip()), 0)
        self.assertIn("Campaign: Ozzaskin", brief)
        self.assertIn("Durasi klip: 30-60 detik", brief)
        self.assertIn("Hook wajib: Kulit nyaman", brief)
        self.assertIn("Bahan 1: Hook Niken", brief)

    def test_folder_sync_preserves_full_value(self):
        value = "projects/campaign-dengan-nama-panjang/ozzaskin"
        self.assertEqual(project_app.sinkron_folder_project(value), value)
        self.assertEqual(
            project_app.js_sinkron_folder_project(),
            "(value) => value",
        )
        with self.assertRaises(ValueError):
            project_app.validasi_folder_project("   ")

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
            "Footage Ozzaskin", "Footage wajib", "Folder Zodia",
            "https://zodia.example/s/1", True,
            "Transkrip dan pilih segmen", "campaign", "Pemakaian",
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
        self.assertEqual(item["cara_pakai"], "transkrip_dan_pilih_segmen")
        self.assertEqual(item["key_message"], "Kulit nyaman")
        self.assertEqual(item["catatan"], "Jangan diedit")

    def test_hashtags_and_tags_split_dedupe_and_keep_prefixes(self):
        data = project_app.bangun_project_dari_form({
            "nama_campaign": "Campaign Sosial",
            "platform": ["tiktok"],
            "hashtags": "#Ozzaskin #Sunscreen, #ozzaskin\nSkincare",
            "tags": "@creator1 @creator2, creator1\n@creator3",
        })

        self.assertEqual(
            data["posting"]["hashtags"],
            ["#Ozzaskin", "#Sunscreen", "#Skincare"],
        )
        self.assertEqual(
            data["posting"]["tags"],
            ["@creator1", "@creator2", "@creator3"],
        )

    def test_structured_components_save_materials_and_normalized_tags(self):
        prefix = [
            str(self.folder), "Ozzaskin", "https://clippo.test/campaign",
            "Ozzaskin", "kecantikan", ["tiktok", "instagram"], "id",
            "2026-12-20", "cpm", "Rp1.000.000", "1.000.000 views",
            "0,5%", "Sunscreen", "Ozzaskin\nSunscreen", "akhir", 30, 10,
            20, "dilarang", True, True, False, None, "Belanja sekarang",
            "", False, "1080p", "9:16", True, False, "dilarang", 30, 60,
            "Kulit nyaman", "Alternatif 1\nAlternatif 2", "Tampilkan produk",
            "Jangan overclaim", ["overclaim"], "Brief lengkap",
            "Momen 1\nMomen 2", "Cerita pemakaian", "Kulit nyaman",
            "Ibu muda", "#Ozzaskin #Sunscreen, #ozzaskin",
            "@creator1 @creator2",
        ]
        self.assertEqual(len(prefix), 45)
        row = [
            "Footage wajib", "Footage wajib", "Folder Zodia",
            "https://zodia.example/s/1", True,
            "Transkrip dan pilih segmen", "campaign", "Pemakaian",
            "Gunakan produk dengan benar", "Untuk dialog terakhir",
        ]
        args = (
            prefix
            + row
            + [""] * (
                project_app.MAX_BAHAN_FORM
                * project_app.KOLOM_BAHAN_FORM - len(row)
            )
            + [10000, "1.000.000 views", "0,5%", 30, "",
               {"0": {
                   "id": "B77",
                   "subfolder": ["nested"],
                   "field_kustom": "tetap",
               }}]
        )
        status, _ = project_app.simpan_form_terstruktur_components(*args)
        data = yaml.safe_load(
            (self.folder / "project.yaml").read_text(encoding="utf-8"))
        manifest = project_manifest.muat_manifest(
            self.folder / "project.yaml")

        self.assertIn("Validasi otomatis: 0 peringatan keras.", status)
        self.assertEqual(data["posting"]["hashtags"],
                         ["#Ozzaskin", "#Sunscreen"])
        self.assertEqual(data["posting"]["tags"],
                         ["@creator1", "@creator2"])
        self.assertEqual(data["bahan"][0]["peran"], "footage_wajib")
        self.assertEqual(data["bahan"][0]["jenis"], "zodia_folder")
        self.assertEqual(data["bahan"][0]["id"], "B77")
        self.assertEqual(data["bahan"][0]["subfolder"], ["nested"])
        self.assertEqual(data["bahan"][0]["field_kustom"], "tetap")
        self.assertEqual(
            data["bahan"][0]["key_message"],
            "Gunakan produk dengan benar",
        )
        self.assertEqual(data["bahan"][0]["catatan"], "Untuk dialog terakhir")
        self.assertEqual(
            project_manifest.validasi_manifest(manifest, data), [],
        )

    def test_add_and_remove_material_rows(self):
        added = project_app.tambah_baris_bahan([0], {})
        self.assertEqual(added[0], [0, 1])
        self.assertEqual(added[2], "Baris bahan 2 ditambahkan.")
        self.assertTrue(added[4]["visible"])
        self.assertEqual(len(added), 23)

        removed = project_app.hapus_baris_bahan(
            0, [0, 1], {},
        )
        self.assertEqual(removed[0], [1])
        self.assertEqual(removed[3]["value"], "")
        self.assertEqual(removed[12]["value"], "")
        self.assertFalse(removed[-1]["visible"])
        self.assertEqual(len(removed), 14)

        minimum = project_app.hapus_baris_bahan(0, [0], {})
        self.assertEqual(minimum[0], [0])
        self.assertTrue(minimum[-1]["visible"])
        self.assertEqual(len(minimum), 14)

        active = [0]
        active, original, _, *visibility = project_app.tambah_baris_bahan(
            active, {},
        )
        active, original, _, *fields = project_app.hapus_baris_bahan(
            1, active, original,
        )
        active, original, _, *visibility = project_app.tambah_baris_bahan(
            active, original,
        )
        self.assertEqual(active, [0, 1])
        self.assertEqual(len(visibility), 20)

        maximum = project_app.tambah_baris_bahan(
            list(range(project_app.MAX_BAHAN_FORM)), {},
        )
        self.assertEqual(maximum[0], list(range(project_app.MAX_BAHAN_FORM)))
        self.assertEqual(len(maximum), 23)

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
                       "masuk_maks_detik": 30, "durasi_min_detik": 10,
                       "durasi_maks_detik": 45, "hard_selling": "dilarang"},
            "hook": {"wajib_persis": "Kulit nyaman",
                     "alternatif": ["Coba sekarang"]},
            "bahan": [{"id": "B01", "nama": "Hook", "peran": "hook",
                       "jenis": "lokal", "url": "", "path": "/tmp/hook.mp4",
                       "wajib": True, "cara_pakai": "aset_utuh",
                       "angle": "Hook", "key_message": "Nyaman",
                       "catatan": "Utama", "subfolder": ["nested"],
                       "field_kustom": "tetap"}],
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
        loaded = project_app.muat_project_terstruktur(self.folder)
        self.assertEqual(len(loaded), 272)
        self.assertEqual(loaded[1], [0])
        self.assertEqual(loaded[3], "Ozzaskin")
        self.assertEqual(loaded[17], 30)
        self.assertEqual(loaded[18], 10)
        self.assertEqual(loaded[19], 45)
        self.assertEqual(loaded[47], "Hook")
        self.assertEqual(loaded[48], "Hook")
        self.assertEqual(loaded[49], "File lokal")
        self.assertEqual(loaded[50], "/tmp/hook.mp4")
        self.assertTrue(loaded[-20]["visible"])
        save_args = [
            str(self.folder),
            *loaded[3:47],
            *loaded[47:247],
            *loaded[247:252],
            loaded[2],
        ]
        save_args[1] = "Ozzaskin edit"
        project_app.simpan_form_terstruktur_components(*save_args)
        saved = yaml.safe_load(
            (self.folder / "project.yaml").read_text(encoding="utf-8"))
        self.assertEqual(saved["nama"], "Ozzaskin edit")
        self.assertEqual(saved["produk"]["masuk_maks_detik"], 30)
        self.assertEqual(saved["produk"]["durasi_min_detik"], 10)
        self.assertEqual(saved["produk"]["durasi_maks_detik"], 45)
        self.assertEqual(saved["bahan"][0]["subfolder"], ["nested"])
        self.assertEqual(saved["bahan"][0]["field_kustom"], "tetap")
        self.assertEqual(saved["bahan"][0]["key_message"], "Nyaman")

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
