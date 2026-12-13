import tempfile
import unittest
from pathlib import Path

import yaml

import project_app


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


if __name__ == "__main__":
    unittest.main()
