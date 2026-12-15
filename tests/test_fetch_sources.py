import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import fetch_sources


class TestFetchSources(unittest.TestCase):
    def test_ytdlp_reads_fake_stream_and_filters_partial_candidates(self):
        with tempfile.TemporaryDirectory(prefix="clippro-ytdlp-test-") as tmp:
            output = Path(tmp)

            class FakeProcess:
                def __init__(self):
                    self.stdout = io.StringIO(
                        "[download] 25.0% of 100MiB\n"
                        "[Merger] Merging formats\n"
                    )
                    self.returncode = 0
                    self.command = None

                def poll(self):
                    return self.returncode

                def wait(self, timeout=None):
                    return self.returncode

                def terminate(self):
                    self.returncode = -15

                def kill(self):
                    self.returncode = -9

            fake = FakeProcess()

            def fake_popen(command, **kwargs):
                fake.command = command
                return fake

            (output / "Video.mp4.part").write_bytes(b"partial")
            (output / "Video.mp4.ytdl").write_bytes(b"partial")
            (output / "Video.mp4").write_bytes(b"complete")
            fake_output = io.StringIO()

            with patch.object(fetch_sources.subprocess, "Popen",
                              side_effect=fake_popen):
                selected = fetch_sources._unduh_ytdlp(
                    "https://youtube.com/watch?v=test",
                    output,
                    "Video",
                    clock=lambda: 0.0,
                    stream=fake_output,
                )

            self.assertEqual(selected, output / "Video.mp4")
            self.assertIn("--newline", fake.command)
            self.assertIn("--continue", fake.command)
            self.assertIn("[download] 25.0%", fake_output.getvalue())

    def test_format_progress_includes_bytes_speed_and_eta(self):
        text = fetch_sources.format_progress(
            downloaded=60 * 1024 * 1024,
            total=100 * 1024 * 1024,
            started_at=10.0,
            now=20.0,
            start_bytes=10 * 1024 * 1024,
        )
        self.assertIn("60.0 MB / 100.0 MB", text)
        self.assertIn("60.0%", text)
        self.assertIn("5.00 MB/s", text)
        self.assertIn("ETA 8s", text)

    def test_stall_monitor_uses_fake_clock_and_stream(self):
        class Clock:
            def __init__(self):
                self.value = 0.0

            def __call__(self):
                return self.value

        clock = Clock()
        output = io.StringIO()
        monitor = fetch_sources._ProgressMonitor(
            "https://cloud.example/folder/download",
            total=200 * 1024 * 1024,
            stall_timeout=120,
            clock=clock,
            stream=output,
            start_bytes=50 * 1024 * 1024,
        )
        monitor.update(50 * 1024 * 1024)
        clock.value = 119
        monitor.check_stall()
        clock.value = 121
        with self.assertRaisesRegex(RuntimeError, "stall.*50\\.0 MB"):
            monitor.check_stall()

    def test_http_download_keeps_partial_and_reports_resume(self):
        with tempfile.TemporaryDirectory(prefix="clippro-http-stall-") as tmp:
            target = Path(tmp) / "archive.zip"
            partial = target.with_name("archive.zip.part")

            class StallResponse:
                status = 200
                headers = {"Content-Length": "10485760"}

                def __enter__(self):
                    return self

                def __exit__(self, *args):
                    return False

                def read(self, size):
                    raise TimeoutError("simulated stall")

            with patch.object(fetch_sources.urllib.request, "urlopen",
                              return_value=StallResponse()):
                with self.assertRaisesRegex(
                        RuntimeError, "File parsial dipertahankan"):
                    fetch_sources._unduh_http(
                        "https://cloud.example/download", target,
                        stall_timeout=120, clock=lambda: 0.0)

            self.assertTrue(partial.exists())

    def test_partial_download_is_not_treated_as_complete(self):
        with tempfile.TemporaryDirectory(prefix="clippro-fetch-test-") as tmp:
            output = Path(tmp)
            (output / "source.mp4.part").write_bytes(b"partial")
            final = output / "source.mp4"

            with patch.object(fetch_sources, "_unduh_http",
                              return_value=final) as download:
                result = fetch_sources.unduh_sumber(
                    "https://example.com/source.mp4", output, "source")

            download.assert_called_once()
            self.assertEqual(result["file"], str(final))

    def test_local_video_is_copied_into_project_materials(self):
        with tempfile.TemporaryDirectory(prefix="clippro-fetch-local-") as tmp:
            root = Path(tmp)
            source = root / "official-video.mp4"
            source.write_bytes(b"video")
            materials = root / "project" / "bahan"

            result = fetch_sources.unduh_sumber(
                str(source), materials, "Podcast resmi")

            copied = materials / "Podcast-resmi.mp4"
            self.assertEqual(result["file"], str(copied))
            self.assertEqual(copied.read_bytes(), b"video")

    def test_asset_download_continues_after_source_failure(self):
        with tempfile.TemporaryDirectory(prefix="clippro-fetch-all-") as tmp:
            root = Path(tmp)
            manifest = SimpleNamespace(
                sumber=[SimpleNamespace(
                    url="https://youtube.com/watch?v=blocked",
                    path="", nama="Podcast")],
                aset=[{"url": "https://drive.google.com/drive/folders/asset",
                       "nama": "Footage folder"}],
                brief_url="",
                folder=root,
                dir_bahan=root / "bahan",
                dir_aset=root / "aset",
                siapkan_folder=lambda: None,
            )
            asset_result = {
                "nama": "Footage folder",
                "jenis": "drive_folder",
                "file": str(root / "aset" / "asset.mp4"),
            }
            with patch.object(
                    fetch_sources, "unduh_sumber",
                    side_effect=[RuntimeError("source blocked"), asset_result]
            ) as download:
                results = fetch_sources.unduh_semua(manifest)

            self.assertEqual(download.call_count, 2)
            self.assertEqual(results[0]["error"], "source blocked")
            self.assertEqual(results[1], asset_result)

    def test_drive_folder_flattens_files_from_nested_folders(self):
        with tempfile.TemporaryDirectory(prefix="clippro-drive-folder-") as tmp:
            root = Path(tmp)
            output = root / "aset"

            def fake_download_folder(id, output, **kwargs):
                inner = Path(output) / "nested" / "clips"
                inner.mkdir(parents=True)
                (inner / "hook.mp4").write_bytes(b"hook")

            with patch("gdown.download_folder",
                       side_effect=fake_download_folder):
                first = fetch_sources._unduh_drive_folder(
                    "folder-id", output, "Hook-Niken")

            copied = output / "Hook-Niken__hook.mp4"
            self.assertEqual(first, copied)
            self.assertEqual(copied.read_bytes(), b"hook")

    def test_nextcloud_folder_extracts_files_from_nested_folders(self):
        with tempfile.TemporaryDirectory(
                prefix="clippro-nextcloud-folder-") as tmp:
            output = Path(tmp) / "aset"
            archive_data = io.BytesIO()
            with zipfile.ZipFile(archive_data, "w") as archive:
                archive.writestr("General/Niken/clip.mp4", b"general")
                archive.writestr("Produk/product.mp4", b"product")

            def fake_download(url, target):
                target.write_bytes(archive_data.getvalue())
                return target

            with patch.object(
                    fetch_sources, "_nextcloud_metadata",
                    return_value={
                        "mimetype": "httpd/unix-directory",
                        "filename": "Campaign",
                        "filesize": "100",
                    }), patch.object(
                        fetch_sources, "_unduh_http",
                        side_effect=fake_download):
                first = fetch_sources._unduh_nextcloud(
                    "https://cloud.example/index.php/s/share", output,
                    "Footage")

            general = output / "Footage__General__Niken__clip.mp4"
            product = output / "Footage__Produk__product.mp4"
            self.assertEqual(first, general)
            self.assertEqual(general.read_bytes(), b"general")
            self.assertEqual(product.read_bytes(), b"product")
            self.assertTrue((output / ".Footage.complete").is_file())

            with patch.object(
                    fetch_sources, "_nextcloud_metadata",
                    return_value={"mimetype": "httpd/unix-directory"}), \
                    patch.object(fetch_sources, "_unduh_http",
                                 side_effect=AssertionError(
                                     "folder should not be downloaded again")
                                 ) as download:
                repeated = fetch_sources._unduh_nextcloud(
                    "https://cloud.example/index.php/s/share", output,
                    "Footage")
            download.assert_not_called()
            self.assertEqual(repeated, first)

    def test_nextcloud_folder_rejects_zip_path_traversal(self):
        with tempfile.TemporaryDirectory(
                prefix="clippro-nextcloud-unsafe-") as tmp:
            root = Path(tmp)
            output = root / "aset"
            archive_data = io.BytesIO()
            with zipfile.ZipFile(archive_data, "w") as archive:
                archive.writestr("../escape.mp4", b"unsafe")

            def fake_download(url, target):
                target.write_bytes(archive_data.getvalue())
                return target

            with patch.object(
                    fetch_sources, "_nextcloud_metadata",
                    return_value={"mimetype": "httpd/unix-directory"}), \
                    patch.object(fetch_sources, "_unduh_http",
                                 side_effect=fake_download):
                with self.assertRaisesRegex(
                        RuntimeError, "Path tidak aman"):
                    fetch_sources._unduh_nextcloud(
                        "https://cloud.example/index.php/s/share", output,
                        "Footage")

            self.assertFalse((root / "escape.mp4").exists())
            self.assertFalse((output / ".Footage.complete").exists())

    def test_nextcloud_file_keeps_its_real_extension(self):
        with tempfile.TemporaryDirectory(
                prefix="clippro-nextcloud-file-") as tmp:
            output = Path(tmp) / "aset"
            target = output / "Brief.pdf"
            with patch.object(
                    fetch_sources, "_nextcloud_metadata",
                    return_value={
                        "mimetype": "application/pdf",
                        "filename": "brief.pdf",
                    }), patch.object(fetch_sources, "_unduh_http",
                                    return_value=target) as download:
                result = fetch_sources._unduh_nextcloud(
                    "https://cloud.example/index.php/s/share", output,
                    "Brief")

            download.assert_called_once_with(
                "https://cloud.example/index.php/s/share/download", target)
            self.assertEqual(result, target)

    def test_existing_asset_prefix_is_skipped_without_download(self):
        with tempfile.TemporaryDirectory(
                prefix="clippro-fetch-existing-") as tmp:
            root = Path(tmp)
            bahan = root / "bahan"
            aset = root / "aset"
            bahan.mkdir()
            aset.mkdir()
            lama = bahan / (
                "FOOTAGE-WAJIB-PRODUK---Zodia-General-dan-Produk__clip.mp4"
            )
            lama.write_bytes(b"old-footage")

            with patch.object(fetch_sources, "_unduh_http",
                              side_effect=AssertionError(
                                  "network download should be skipped")) as download:
                hasil = fetch_sources.unduh_sumber(
                    "https://cloud.example/index.php/s/share",
                    aset,
                    "FOOTAGE-WAJIB-PRODUK",
                )

            download.assert_not_called()
            self.assertTrue(hasil["dilewati"])
            self.assertEqual(Path(hasil["file"]), lama)


if __name__ == "__main__":
    unittest.main()
