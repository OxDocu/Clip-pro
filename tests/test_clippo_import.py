from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

import clippo_import
import project_manifest
import project_app


REPO = Path(__file__).resolve().parent.parent
FIXTURES = Path(__file__).resolve().parent / "fixtures"


class FakeResponse:
    status_code = 200

    def __init__(self, text):
        self.text = text


class TestClippoImport(unittest.TestCase):
    def parse(self, name):
        raw = (FIXTURES / name).read_text(encoding="utf-8")
        return clippo_import.parse_campaign_text(
            raw, campaign_url="https://app.clippo.id/campaigns/test")

    def test_protabumin_fixture_extracts_main_fields_and_material_roles(self):
        data = self.parse("clippo_protabumin.html")
        campaign = data["campaign"]
        self.assertEqual(data["nama"], "Protabumin Careos")
        self.assertIn("tiktok", campaign["platform"])
        self.assertEqual(campaign["kategori"], "kesehatan")
        self.assertEqual(campaign["mulai"], "2026-12-20")
        self.assertEqual(campaign["bayaran"]["jenis"], "cpm")
        self.assertEqual(campaign["bayaran"]["nilai"], 150000)
        self.assertEqual(campaign["bayaran"]["klaim_maks_views"], 1000000)
        self.assertEqual(data["syarat_submit"]["min_views"], 1000000)
        self.assertEqual(data["syarat_submit"]["min_like_rate_persen"], 0.5)
        self.assertEqual(campaign["durasi_detik"], {"min": 30, "maks": 60})
        self.assertTrue(campaign["keranjang_kuning"])
        self.assertEqual(campaign["keranjang_kuning_min_hari"], 7)
        roles = {item["peran"] for item in data["bahan"]}
        self.assertIn("footage_wajib", roles)
        self.assertIn("brief", roles)
        self.assertIn("surat_izin", roles)
        types = {item["jenis"] for item in data["bahan"]}
        self.assertIn("zodia_folder", types)
        self.assertIn("google_doc", types)
        self.assertIn("drive_file", types)

    def test_indonesian_number_formats_are_normalized(self):
        cases = {
            "1.000": 1000,
            "Rp1.000.000": 1000000,
            "1.234.567": 1234567,
            "1 000 000": 1000000,
            "123.45": 123.45,
            "0,5": 0.5,
            "0,5%": 0.5,
            "1.000.000 views": 1000000,
            "1.000.000 view": 1000000,
            "1.500.000 tayangan": 1500000,
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(
                    clippo_import.parse_angka_indonesia(raw),
                    expected,
                )

        data = self.parse("clippo_angka.html")
        campaign = data["campaign"]
        self.assertEqual(campaign["bayaran"]["nilai"], 1000000)
        self.assertEqual(campaign["bayaran"]["klaim_maks_views"], 2500000)
        self.assertEqual(campaign["bayaran"]["sisa_budget_persen"], 12.5)
        self.assertEqual(data["syarat_submit"]["min_views"], 1500000)
        self.assertEqual(data["syarat_submit"]["min_followers"], 10000)
        self.assertEqual(data["syarat_submit"]["min_like_rate_persen"], 0.5)

    def test_ozzaskin_fixture_extracts_hook_podcast_and_drive(self):
        data = self.parse("clippo_ozzaskin.html")
        roles = {item["peran"]: item for item in data["bahan"]}
        self.assertIn("footage_wajib", roles)
        self.assertIn("isi", roles)
        self.assertIn("hook", roles)
        types = {item["jenis"] for item in data["bahan"]}
        self.assertIn("zodia_folder", types)
        self.assertIn("youtube", types)
        self.assertIn("drive_folder", types)
        self.assertEqual(data["posting"]["hashtags"], ["#Ozzaskin"])
        self.assertEqual(data["hook"]["wajib_persis"],
                         "Kulit terasa lebih nyaman")

    def test_juva_fixture_extracts_angles_sheet_and_manual_checks(self):
        data = self.parse("clippo_juva.html")
        types = {item["jenis"] for item in data["bahan"]}
        self.assertIn("zodia_folder", types)
        self.assertIn("google_sheet", types)
        self.assertIn("tiktok", types)
        roles = {item["peran"] for item in data["bahan"]}
        self.assertIn("footage_wajib", roles)
        self.assertIn("isi", roles)
        self.assertTrue(data["perlu_cek_manual"])

    def test_unreadable_numbers_are_manual_and_import_continues(self):
        data = clippo_import.parse_campaign_text(
            "Nama campaign: Angka Tidak Pasti\n"
            "Bayaran CPM: belum diketahui\n"
            "Minimal views: belum diketahui\n"
            "Like rate minimal: belum diketahui%\n"
        )
        self.assertEqual(data["campaign"]["bayaran"]["nilai"], "")
        self.assertIsNone(data["syarat_submit"]["min_views"])
        self.assertIsNone(data["syarat_submit"]["min_like_rate_persen"])
        manual = "\n".join(
            item["teks"] if isinstance(item, dict) else str(item)
            for item in data["perlu_cek_manual"]
        )
        self.assertIn("bayaran", manual.lower())
        self.assertIn("views", manual.lower())
        self.assertIn("like rate", manual.lower())

    def test_login_gated_text_fails_clearly(self):
        raw = (FIXTURES / "clippo_login.txt").read_text(encoding="utf-8")
        with self.assertRaisesRegex(
                clippo_import.ClippoImportError,
                "login-gated|CLIPPO_COOKIE|--from-html"):
            clippo_import.parse_campaign_text(raw)

    def test_login_gated_http_response_has_cookie_guidance(self):
        response = FakeResponse(
            "<html><body>Silakan login untuk melanjutkan</body></html>")
        with patch("clippo_import.requests.get", return_value=response):
            with self.assertRaisesRegex(
                    clippo_import.ClippoImportError,
                    "login-gated|CLIPPO_COOKIE|--from-html"):
                clippo_import.dari_url(
                    "https://app.clippo.id/campaigns/login")

    def test_import_writes_files_and_validator_is_available(self):
        data = self.parse("clippo_ozzaskin.html")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "ozzaskin"
            output = clippo_import.impor_ke_folder(data, folder)
            self.assertTrue((folder / "project.yaml").exists())
            self.assertTrue((folder / "brief.txt").exists())
            self.assertTrue((folder / "ringkasan-clippo.md").exists())
            manifest = project_manifest.muat_manifest(
                folder / "project.yaml")
            raw = yaml.safe_load((folder / "project.yaml").read_text(
                encoding="utf-8"))
            warnings = project_manifest.validasi_manifest(manifest, raw)
            self.assertIsInstance(warnings, list)
            self.assertEqual(output["folder"], str(folder))

    def test_ui_import_paste_writes_preview_without_fetch(self):
        raw = (FIXTURES / "clippo_juva.html").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "juva"
            status, summary, yaml_text = project_app.impor_clippo_ui(
                str(folder), "Juva", "", raw)
            self.assertIn("Impor selesai", status)
            self.assertIn("Perlu cek manual", summary)
            self.assertIn("versi_skema: 2", yaml_text)
            self.assertTrue((folder / "brief.txt").exists())


if __name__ == "__main__":
    unittest.main()
