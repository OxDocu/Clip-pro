import json
import os
import tempfile
import unittest
from pathlib import Path

import yaml

import project_app
import segment_selector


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
