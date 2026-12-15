from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import piece_exporter
import project_manifest


class TestProjectSchemaV2(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="clippro-schema-test-")
        self.folder = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_parse_three_v2_campaign_examples(self):
        for campaign in ("protabumin", "ozzaskin", "juva"):
            manifest = project_manifest.muat_manifest(
                REPO / "contoh" / campaign / "project.yaml")
            self.assertEqual(manifest.versi_skema, 2)
            self.assertTrue(manifest.campaign.nama)
            self.assertTrue(manifest.campaign.platform)
            self.assertTrue(manifest.bahan)

    def test_legacy_manifest_maps_to_v2_model(self):
        p = self.folder / "project.yaml"
        p.write_text(
            'nama: "Lama"\n'
            "platform: [tiktok]\n"
            "bahasa: id\n"
            "sumber:\n"
            '  - nama: "Hook lama"\n'
            '    url: "https://example.com/hook.mp4"\n'
            "    wajib: true\n"
            "aset:\n"
            '  - nama: "Logo lama"\n'
            '    url: "https://example.com/logo.png"\n',
            encoding="utf-8")
        manifest = project_manifest.muat_manifest(p)
        self.assertEqual(manifest.versi_skema, 1)
        self.assertEqual(manifest.campaign.nama, "Lama")
        self.assertEqual(manifest.sumber[0].nama, "Hook lama")
        self.assertEqual(manifest.bahan[0].peran, "hook")
        self.assertEqual(manifest.bahan[1].peran, "logo")

    def test_validator_reports_each_hard_warning(self):
        data = {
            "versi_skema": 2,
            "campaign": {
                "nama": "",
                "platform": [],
                "durasi_detik": {"min": None, "maks": None},
                "ai_editing": "dilarang",
                "keranjang_kuning": True,
            },
            "produk": {
                "nama": "Produk",
                "wajib_tampil": True,
                "posisi": "",
                "masuk_maks_detik": None,
            },
            "bahan": [{
                "id": "B01", "nama": "Bahan wajib",
                "peran": "isi", "url": "", "path": "", "wajib": True,
            }],
            "hook": {},
            "aturan": {
                "larangan": [{"kode": "kode_ganjil", "teks": "X"}],
            },
            "posting": {"hashtags": []},
            "perlu_cek_manual": ["Warna logo ambigu"],
            "brief": {"teks": "Hashtag wajib dipakai", "file": ""},
            "render": {"caption": True},
        }
        p = self.folder / "project.yaml"
        p.write_text(yaml.safe_dump(data, allow_unicode=True,
                                   sort_keys=False), encoding="utf-8")
        manifest = project_manifest.muat_manifest(p)
        warnings = project_manifest.validasi_manifest(manifest, data)
        codes = {w["kode"] for w in warnings}
        required = {
            "nama_kosong", "platform_kosong", "durasi_kosong",
            "bahan_wajib_tanpa_lokasi", "produk_wajib_timing_tidak_jelas",
            "ai_editing_caption_bakar", "keranjang_kuning_min_hari",
            "hashtag_kosong", "perlu_cek_manual",
            "kode_larangan_tidak_dikenal",
        }
        self.assertTrue(required.issubset(codes), (required - codes, warnings))

    def test_unknown_yaml_field_remains_visible_as_warning(self):
        data = {
            "versi_skema": 2,
            "nama": "Tes",
            "campaign": {"platform": ["tiktok"],
                         "durasi_detik": {"min": 20, "maks": 30}},
            "field_baru_asing": {"nilai": 1},
        }
        p = self.folder / "project.yaml"
        p.write_text(yaml.safe_dump(data, allow_unicode=True,
                                   sort_keys=False), encoding="utf-8")
        manifest = project_manifest.muat_manifest(p)
        warnings = project_manifest.validasi_manifest(manifest, data)
        self.assertIn("field_tidak_dikenal",
                      {w["kode"] for w in warnings})

    def test_export_groups_by_v2_material_role(self):
        p = self.folder / "project.yaml"
        p.write_text(
            'versi_skema: 2\n'
            'campaign:\n'
            '  nama: "Grouping"\n'
            '  platform: [tiktok]\n'
            '  durasi_detik: {min: 20, maks: 30}\n'
            'bahan:\n'
            '  - id: "B01"\n'
            '    nama: "Hook khusus.mp4"\n'
            '    peran: hook\n'
            '  - id: "B02"\n'
            '    nama: "Testimoni akhir.mp4"\n'
            '    peran: testimoni\n',
            encoding="utf-8")
        self.assertEqual(
            piece_exporter._peran(
                self.folder, {"file": "Hook khusus.mp4"}),
            "hook")
        self.assertEqual(
            piece_exporter._peran(
                self.folder, {"file": "Testimoni akhir.mp4"}),
            "testimoni")
        self.assertEqual(
            piece_exporter._peran(
                self.folder,
                {"file": "Hook khusus__ssstik.io_1796981933410.mp4"}),
            "hook")

    def test_legacy_fetch_names_infer_product_general_and_podcast_roles(self):
        self.assertEqual(
            piece_exporter._peran(
                self.folder,
                {"file": "FOOTAGE-WAJIB-PRODUK---Zodia__Produk__clip.mp4",
                 "peran": "b-roll"}),
            "produk-akhir")
        self.assertEqual(
            piece_exporter._peran(
                self.folder,
                {"file": "FOOTAGE-WAJIB-PRODUK---Zodia__General__clip.mp4",
                 "peran": "b-roll"}),
            "isi")
        self.assertEqual(
            piece_exporter._peran(
                self.folder,
                {"file": "LUNA & BOIYEN SHOCK podcast.mp4"}),
            "isi")

    def test_brief_fill_does_not_overwrite_manual_fields(self):
        data = {
            "versi_skema": 2,
            "campaign": {
                "durasi_detik": {"min": 15, "maks": 20},
            },
            "produk": {
                "posisi": "awal",
                "masuk_maks_detik": 4,
            },
            "hook": {"wajib_persis": "Hook manual", "maks_detik": 2},
            "posting": {"hashtags": ["#Manual"]},
            "aturan": {"momen_wajib": ["Momen manual"]},
        }
        teks = (
            "Durasi konten 30-60 detik. "
            "Produk di bagian akhir maksimal masuk detik 35. "
            'Hook wajib: "Hook dari brief". '
            "Momen wajib: Cerita dari brief. "
            "Dilarang overclaim. "
            "#Otomatis"
        )
        result = project_manifest.isi_skema_v2_dari_brief(data, teks)
        self.assertEqual(result["campaign"]["durasi_detik"]["min"], 15)
        self.assertEqual(result["campaign"]["durasi_detik"]["maks"], 20)
        self.assertEqual(result["produk"]["posisi"], "awal")
        self.assertEqual(result["produk"]["masuk_maks_detik"], 4)
        self.assertEqual(result["hook"]["wajib_persis"], "Hook manual")
        self.assertEqual(result["hook"]["maks_detik"], 2)
        self.assertEqual(result["posting"]["hashtags"], ["#Manual"])
        self.assertEqual(result["aturan"]["momen_wajib"], ["Momen manual"])


if __name__ == "__main__":
    unittest.main()
