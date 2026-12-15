"""Tes unit mode project Clippo: selector, compliance, submission, assembler.

Semua tes memakai fixture transkrip sintetis (cache JSON) — tidak ada
whisper, tidak ada render video. Jalankan:
    venv/bin/python -m unittest discover -s tests -v
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import os
from unittest import mock

import assembler
import brief_analyzer
import compliance
import gemini_client
import guide
import piece_exporter
import segment_selector as sel
import submission


def buat_segs(spesifikasi):
    """[(mulai, selesai, teks)] -> segmen ala clipforge.transcribe()."""
    segs = []
    for mulai, selesai, teks in spesifikasi:
        kata_teks = teks.split()
        langkah = (selesai - mulai) / len(kata_teks)
        words = [{"word": w,
                  "start": round(mulai + i * langkah, 3),
                  "end": round(mulai + (i + 1) * langkah, 3)}
                 for i, w in enumerate(kata_teks)]
        segs.append({"start": mulai, "end": selesai, "text": teks,
                     "words": words})
    return segs


SEGS_A = buat_segs([
    (0.0, 20.0, "kenapa luka caesar lama keringnya banyak ibu bertanya "
                "seperti ini setiap hari"),
    (20.0, 50.0, "nah protabumin careos ini kapsul ikan gabus untuk "
                 "pemulihan ibu setelah melahirkan"),
    (50.0, 80.0, "dapatkan diskon lima puluh persen hanya hari ini "
                 "buruan cek keranjang sekarang juga ya"),
])
SEGS_B = buat_segs([
    (0.0, 40.0, "aktivitas ibu setiap hari menggendong bayi berjalan "
                "santai di rumah saja kok tenang"),
    (40.0, 70.0, "protabumin careos kapsul ikan gabus untuk pemulihan "
                 "ibu pasca melahirkan yang nyaman"),
])


class ProjectFixture(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="clippro-test-"))
        (self.dir / "bahan").mkdir()
        (self.dir / "transkrip").mkdir()
        (self.dir / "output").mkdir()
        aturan = (REPO / "contoh" / "protabumin" / "aturan.json")
        shutil.copy(aturan, self.dir / "aturan.json")
        self.aturan = json.loads(aturan.read_text(encoding="utf-8"))
        (self.dir / "project.yaml").write_text(
            'nama: "Project Tes"\nplatform: [tiktok]\nbahasa: id\n',
            encoding="utf-8")
        for nama, segs in (("bahan-a", SEGS_A), ("bahan-b", SEGS_B)):
            (self.dir / "bahan" / f"{nama}.mp4").write_bytes(b"")
            (self.dir / "transkrip" / f"{nama}.json").write_text(
                json.dumps(segs), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class TestSelector(ProjectFixture):
    def test_mode_produk_akhir_isi_tanpa_produk_tidak_dikalahkan_produk(self):
        aturan = json.loads(json.dumps(self.aturan))
        aturan["produk_posisi"] = "akhir"
        frasa = sel.kata_kunci_produk(aturan)
        angle = sel.kata_angle(aturan)
        kata = sel.ratakan_kata(buat_segs([
            (0.0, 30.0, "cerita masa kecil ikut ayah mendalang "
                        "tentang kehidupan sekolah"),
        ]))
        isi = sel.nilai_kandidat(kata, 0.0, 30.0, aturan, frasa, angle)

        kata_ngaco = sel.ratakan_kata(buat_segs([
            (0.0, 30.0, "protabumin careos pembahasan ngaco selesai"),
        ]))
        ngaco = sel.nilai_kandidat(
            kata_ngaco, 0.0, 30.0, aturan, frasa, angle)
        self.assertGreater(isi["skor"], ngaco["skor"])
        self.assertFalse(any("+10" in a for a in ngaco["alasan"]))

    def test_dedupe_overlap_lebih_dari_lima_puluh_persen(self):
        kandidat = [
            {"file": "a.mp4", "mulai": 0.0, "selesai": 40.0, "skor": 8.0},
            {"file": "a.mp4", "mulai": 10.0, "selesai": 35.0, "skor": 5.0},
            {"file": "a.mp4", "mulai": 40.0, "selesai": 50.0, "skor": 4.0},
        ]
        hasil = sel.buang_tumpang_tindih(kandidat)
        self.assertEqual(len(hasil), 2)
        self.assertEqual(hasil[0]["skor"], 8.0)

    def test_momen_stopword_tidak_memberi_skor_dan_tampil_frasa(self):
        aturan = json.loads(json.dumps(self.aturan))
        aturan["momen_wajib"] = ["laki punya tidak"]
        segs = buat_segs([
            (0.0, 30.0, "laki punya tidak"),
        ])
        kata = sel.ratakan_kata(segs)
        nilai = sel.nilai_kandidat(
            kata, 0.0, 30.0, aturan,
            sel.kata_kunci_produk(aturan), sel.kata_angle(aturan))
        self.assertFalse(any("Momen wajib cocok" in a for a in nilai["alasan"]))

    def test_momen_frasal_tampil_utuh(self):
        aturan = json.loads(json.dumps(self.aturan))
        aturan["produk_posisi"] = "akhir"
        aturan["momen_wajib"] = ["cerita masa kecil ikut ayah mendalang"]
        segs = buat_segs([
            (0.0, 30.0, "cerita masa kecil ikut ayah mendalang"),
        ])
        nilai = sel.nilai_kandidat(
            sel.ratakan_kata(segs), 0.0, 30.0, aturan,
            sel.kata_kunci_produk(aturan), sel.kata_angle(aturan))
        alasan = " ".join(nilai["alasan"])
        self.assertIn("cerita masa kecil ikut ayah mendalang", alasan)
        self.assertNotIn("Momen wajib cocok: ['kecil'", alasan)

    def test_momen_ozzaskin_partial_match_mengalahkan_kata_tanya_generic(self):
        aturan = json.loads(json.dumps(self.aturan))
        aturan["produk_posisi"] = "akhir"
        aturan["momen_wajib"] = [
            "kapok pacaran",
            "jadwal sekolah fleksibel",
            "fans datang naik bus",
            "product shot mengikuti pembahasan Vior",
        ]
        frasa = sel.kata_kunci_produk(aturan)
        angle = sel.kata_angle(aturan)
        generik = sel.nilai_kandidat(
            sel.ratakan_kata(buat_segs([
                (0.0, 30.0, "apa kabar semuanya kenapa kamu di sini"),
            ])),
            0.0, 30.0, aturan, frasa, angle)
        wajib = sel.nilai_kandidat(
            sel.ratakan_kata(buat_segs([
                (0.0, 30.0, "akhirnya aku kapok pacaran jadwal sekolah "
                            "fleksibel fans naik bus dan product shot Vior"),
            ])),
            0.0, 30.0, aturan, frasa, angle)
        self.assertGreater(wajib["skor"], generik["skor"])
        self.assertTrue(any("Momen wajib cocok" in a for a in wajib["alasan"]))

    def test_momen_aturan_lama_satu_string_tetap_dibagi_selector(self):
        aturan = json.loads(json.dumps(self.aturan))
        aturan["produk_posisi"] = "akhir"
        aturan["momen_wajib"] = [
            "dimasukkan: kapok pacaran, tidak punya teman dekat, "
            "laki-laki segan mendekati, masa kecil ikut ayah mendalang, "
            "fans datang naik bus, syarat makeup, jadwal sekolah fleksibel, "
            "lagu Negoro Angin di akhir, product shot mengikuti pembahasan Vior."
        ]
        frasa = sel.kata_kunci_produk(aturan)
        angle = sel.kata_angle(aturan)

        generik = sel.nilai_kandidat(
            sel.ratakan_kata(buat_segs([
                (0.0, 30.0, "apa kabar semuanya"),
            ])),
            0.0, 30.0, aturan, frasa, angle)
        makeup = sel.nilai_kandidat(
            sel.ratakan_kata(buat_segs([
                (0.0, 30.0, "aku pernah kapok pacaran dan syarat makeup"),
            ])),
            0.0, 30.0, aturan, frasa, angle)

        self.assertGreater(makeup["skor"], generik["skor"])
        self.assertTrue(any("Momen wajib cocok" in a for a in makeup["alasan"]))

    def test_formatter_progress_bahan_memuat_i_n_eta_elapsed(self):
        teks = sel.format_progress_bahan(
            2, 4, "bahan.mp4", started_at=100.0, now=130.0,
            selesai_item=False)
        self.assertIn("2/4", teks)
        self.assertIn("bahan.mp4", teks)
        self.assertIn("elapsed 30s", teks)
        self.assertIn("ETA", teks)
        cache = sel.format_progress_bahan(
            3, 4, "cache.mp4", started_at=100.0, now=100.0,
            selesai_item=True, cache=True)
        self.assertIn("100%", cache)
        self.assertIn("cache selesai seketika", cache)

    def test_produk_akhir_tidak_menolak_isi_tanpa_produk(self):
        aturan = json.loads(json.dumps(self.aturan))
        aturan["produk_posisi"] = "akhir"
        aturan["produk_durasi_detik"] = {"min": 6, "maks": 10}
        segs = buat_segs([
            (0.0, 30.0, "cerita masa kecil mulai ikut ayah mendalang "
                        "dan pengalaman sekolah"),
        ])
        kata = sel.ratakan_kata(segs)
        nilai = sel.nilai_kandidat(
            kata, 0.0, 30.0, aturan, sel.kata_kunci_produk(aturan),
            sel.kata_angle(aturan))
        self.assertFalse(nilai["ditolak"])

    def test_produk_awal_tetap_menolak_isi_tanpa_produk(self):
        segs = buat_segs([
            (0.0, 30.0, "cerita masa kecil mulai ikut ayah mendalang"),
        ])
        kata = sel.ratakan_kata(segs)
        nilai = sel.nilai_kandidat(
            kata, 0.0, 30.0, self.aturan,
            sel.kata_kunci_produk(self.aturan),
            sel.kata_angle(self.aturan))
        self.assertTrue(nilai["ditolak"])

    def test_hard_selling_dipinalti_saat_dilarang(self):
        aturan = json.loads(json.dumps(self.aturan))
        aturan["hard_selling_dilarang"] = True
        aturan["produk_posisi"] = "akhir"
        segs = buat_segs([
            (0.0, 30.0, "beli sekarang klik keranjang dan coba produknya"),
        ])
        kata = sel.ratakan_kata(segs)
        nilai = sel.nilai_kandidat(
            kata, 0.0, 30.0, aturan,
            sel.kata_kunci_produk(aturan),
            sel.kata_angle(aturan))
        self.assertTrue(any("dilarang brief" in a for a in nilai["alasan"]))

    def test_hook_dan_momen_wajib_menambah_skor(self):
        aturan = json.loads(json.dumps(self.aturan))
        aturan["produk_posisi"] = "akhir"
        aturan["hook_wajib"] = "niken sinden cilik sejak kelas dua sd"
        aturan["momen_wajib"] = ["cerita masa kecil ikut ayah mendalang"]
        segs = buat_segs([
            (0.0, 30.0, "niken sinden cilik sejak kelas dua sd "
                        "cerita masa kecil ikut ayah mendalang"),
        ])
        kata = sel.ratakan_kata(segs)
        nilai = sel.nilai_kandidat(
            kata, 0.0, 30.0, aturan,
            sel.kata_kunci_produk(aturan),
            sel.kata_angle(aturan))
        self.assertTrue(any("Hook wajib" in a for a in nilai["alasan"]))
        self.assertTrue(any("Momen wajib" in a for a in nilai["alasan"]))

    def test_produk_terlambat_ditolak(self):
        kata = sel.ratakan_kata(SEGS_B)
        frasa = sel.kata_kunci_produk(self.aturan)
        angle = sel.kata_angle(self.aturan)
        nilai = sel.nilai_kandidat(kata, 0.0, 70.0, self.aturan, frasa, angle)
        self.assertTrue(nilai["ditolak"])

    def test_produk_tepat_waktu_diterima(self):
        kata = sel.ratakan_kata(SEGS_B)
        frasa = sel.kata_kunci_produk(self.aturan)
        angle = sel.kata_angle(self.aturan)
        nilai = sel.nilai_kandidat(kata, 40.0, 70.0, self.aturan, frasa, angle)
        self.assertFalse(nilai["ditolak"])
        self.assertLessEqual(nilai["produk_ke"], 30)

    def test_angka_kena_penalti(self):
        kata = sel.ratakan_kata(SEGS_A)
        frasa = sel.kata_kunci_produk(self.aturan)
        angle = sel.kata_angle(self.aturan)
        bersih = sel.nilai_kandidat(kata, 0.0, 50.0, self.aturan, frasa, angle)
        kotor = sel.nilai_kandidat(kata, 0.0, 80.0, self.aturan, frasa, angle)
        self.assertGreater(bersih["skor"], kotor["skor"])
        self.assertTrue(any("Angka terucap" in a for a in kotor["alasan"]))

    def test_pilih_kandidat_lintas_file(self):
        kandidat = sel.pilih_kandidat(self.dir)
        self.assertTrue(kandidat)
        self.assertTrue(any(k["file"] == "bahan-b.mp4" and k["mulai"] == 40.0
                            for k in kandidat))
        for k in kandidat:
            self.assertGreaterEqual(k["durasi"], 15)
            self.assertLessEqual(k["durasi"], 180)
            self.assertLessEqual(k["produk_ke"], 30)
        self.assertTrue((self.dir / "kandidat-segmen.md").exists())

    def test_select_menghapus_penanda_transkrip_basi(self):
        marker = self.dir / ".kandidat-transkrip-basi"
        marker.write_text("Cache transkrip diedit.\n", encoding="utf-8")
        kandidat = sel.pilih_kandidat(self.dir)
        self.assertTrue(kandidat)
        self.assertFalse(marker.exists())

    def test_select_memakai_cache_edit_tanpa_transkrip_ulang(self):
        edited = json.loads(json.dumps(SEGS_A))
        edited[1]["text"] = "nah protabumin careos ini kapsul ikan gabus"
        (self.dir / "transkrip" / "bahan-a.json").write_text(
            json.dumps(edited), encoding="utf-8")
        with mock.patch.object(
                sel, "buat_model_whisper",
                side_effect=AssertionError("cache harus dipakai")):
            kandidat = sel.pilih_kandidat(self.dir)
        self.assertTrue(kandidat)
        self.assertTrue(any("protabumin careos" in k["cuplikan"]
                            for k in kandidat))

    def test_perintah_transkrip_mempertahankan_cache_yang_sudah_ada(self):
        sebelum = {
            path.name: path.read_bytes()
            for path in (self.dir / "transkrip").glob("*.json")
        }
        with mock.patch.object(
                sel, "buat_model_whisper",
                side_effect=AssertionError("cache tidak boleh ditimpa")):
            baru, dilewati = sel.transkrip_semua(self.dir)
        self.assertEqual((baru, dilewati), (0, 2))
        self.assertEqual(
            {path.name: path.read_bytes()
             for path in (self.dir / "transkrip").glob("*.json")},
            sebelum)
        self.assertFalse((self.dir / "kandidat-segmen.json").exists())

    def test_cache_json_dengan_bom_bisa_dibaca(self):
        cache = self.dir / "transkrip" / "bahan-a.json"
        cache.write_text("\ufeff" + json.dumps(SEGS_A), encoding="utf-8")
        segs = sel.muat_transkrip(self.dir, self.dir / "bahan" / "bahan-a.mp4")
        self.assertEqual(segs[0]["text"], SEGS_A[0]["text"])

    def test_ganti_global_memperbarui_teks_segmen_dan_kata(self):
        segs = buat_segs([
            (0.0, 20.0, "protobomin notrimom"),
            (20.0, 40.0, "PROTOBOMIN notrimom"),
        ])
        diganti, jumlah = sel.ganti_teks_transkrip(
            segs, "protobomin", "protabumin")
        diganti, jumlah_kedua = sel.ganti_teks_transkrip(
            diganti, "notrimom", "nutrimom")
        self.assertEqual(jumlah, 2)
        self.assertEqual(jumlah_kedua, 2)
        self.assertEqual(diganti[0]["text"], "protabumin nutrimom")
        self.assertEqual(
            [word["word"] for word in diganti[1]["words"]],
            ["protabumin", "nutrimom"])
        self.assertEqual(
            [(word["start"], word["end"]) for word in diganti[0]["words"]],
            [(word["start"], word["end"]) for word in segs[0]["words"]])

    def test_salah_dengar_nama_produk_dibenarkan_menghasilkan_kandidat(self):
        aturan = json.loads(json.dumps(self.aturan))
        aturan["produk"]["nama"] = "Protabumin Nutrimom"
        aturan["produk"]["wajib_disebut"] = True
        aturan["produk_wajib_dibahas"] = True
        aturan["hashtags"] = []
        (self.dir / "aturan.json").write_text(
            json.dumps(aturan), encoding="utf-8")
        segs = buat_segs([
            (0.0, 30.0, "protobomin notrimom kapsul ikan gabus untuk "
                        "pemulihan ibu setelah melahirkan dengan nyaman"),
        ])
        cache = self.dir / "transkrip" / "bahan-a.json"
        cache.write_text(json.dumps(segs), encoding="utf-8")
        kandidat_awal = sel.pilih_kandidat(self.dir)
        self.assertFalse(any(k["file"] == "bahan-a.mp4"
                             for k in kandidat_awal))

        koreksi, _ = sel.ganti_teks_transkrip(segs, "protobomin", "protabumin")
        koreksi, _ = sel.ganti_teks_transkrip(koreksi, "notrimom", "nutrimom")
        cache.write_text(json.dumps(koreksi), encoding="utf-8")
        kandidat = sel.pilih_kandidat(self.dir)
        self.assertTrue(any(k["file"] == "bahan-a.mp4" for k in kandidat))

    def test_setujui(self):
        kandidat = sel.pilih_kandidat(self.dir)
        terpilih = sel.setujui(self.dir, [kandidat[0]["id"]])
        self.assertEqual(len(terpilih), 1)
        self.assertTrue((self.dir / "segmen-terpilih.json").exists())
        with self.assertRaises(ValueError):
            sel.setujui(self.dir, ["S99"])


class TestCompliance(ProjectFixture):
    def _cek(self, entry):
        frasa = sel.kata_kunci_produk(self.aturan)
        angle = sel.kata_angle(self.aturan)
        return compliance.cek_klip(self.dir, entry, self.aturan, frasa, angle)

    def test_klip_bersih_lolos(self):
        hasil = self._cek({"id": "S01", "sumber": "bahan-a.mp4",
                           "mulai": 0.0, "selesai": 50.0, "durasi": 50.0,
                           "file": "klip-S01.mp4"})
        self.assertEqual(hasil["status"], "LOLOS")

    def test_klip_ada_angka_gagal(self):
        hasil = self._cek({"id": "S02", "sumber": "bahan-a.mp4",
                           "mulai": 50.0, "selesai": 80.0, "durasi": 30.0,
                           "file": "klip-S02.mp4"})
        self.assertEqual(hasil["status"], "GAGAL")
        self.assertTrue(any(c["aturan"] == "sebut_angka"
                            and c["status"] == "GAGAL" for c in hasil["cek"]))

    def test_klip_produk_terlambat_gagal(self):
        hasil = self._cek({"id": "S03", "sumber": "bahan-b.mp4",
                           "mulai": 0.0, "selesai": 70.0, "durasi": 70.0,
                           "file": "klip-S03.mp4"})
        self.assertEqual(hasil["status"], "GAGAL")
        self.assertTrue(any(c["aturan"] == "produk"
                            and c["status"] == "GAGAL" for c in hasil["cek"]))

    def test_peringatan_kuning_bukan_gagal(self):
        # cek_project butuh entries; buat dari segmen terpilih
        sel.pilih_kandidat(self.dir)
        sel.setujui(self.dir, ["S01"])
        laporan = compliance.cek_project(self.dir)
        self.assertTrue(laporan["catatan_operator"])
        self.assertEqual(laporan["catatan_operator"][0]["kode"], "larangan_ai")
        self.assertTrue((self.dir / "laporan-kepatuhan.md").exists())


class TestPieceExporter(ProjectFixture):
    def _buat_video(self, nama, width, height):
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            self.skipTest("ffmpeg tidak tersedia")
        video = self.dir / "bahan" / nama
        subprocess.run([
            ffmpeg, "-y", "-v", "error",
            "-f", "lavfi", "-i",
            f"color=c=red:s={width}x{height}:d=2:r=30",
            "-f", "lavfi", "-i",
            "sine=frequency=440:duration=2",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(video),
        ], capture_output=True, timeout=60, check=True)
        return video

    def _aproval(self, segmen):
        (self.dir / "segmen-terpilih.json").write_text(
            json.dumps({"terpilih": segmen}, indent=2, ensure_ascii=False),
            encoding="utf-8")

    def test_perintah_ffmpeg_input_seeking_dan_timeout_durasi(self):
        sumber = self.dir / "bahan" / "sumber.mp4"
        sumber.parent.mkdir(parents=True, exist_ok=True)
        sumber.write_bytes(b"sumber")
        tujuan = self.dir / "output" / "S01.mp4"
        pengaturan = {
            "preset": "faster",
            "crf": 18,
            "timeout_min": 600,
            "timeout_multiplier": 4.0,
        }
        with mock.patch.object(
                piece_exporter.subprocess, "run",
                return_value=mock.Mock(
                    returncode=0, stdout="", stderr="")) as run:
            ok, _ = piece_exporter._potong(
                "ffmpeg", sumber, 986.8, 1016.8, tujuan, pengaturan)
        self.assertTrue(ok)
        cmd = run.call_args.args[0]
        ss_index = cmd.index("-ss")
        i_index = cmd.index("-i")
        t_index = cmd.index("-t")
        self.assertLess(ss_index, i_index)
        self.assertLess(i_index, t_index)
        self.assertEqual(cmd[ss_index + 1], "986.800")
        self.assertEqual(cmd[t_index + 1], "30.000")
        self.assertIn("faster", cmd)
        timeout = run.call_args.kwargs["timeout"]
        self.assertGreaterEqual(timeout, 600)
        self.assertEqual(timeout,
                         piece_exporter._timeout_export(30.0, pengaturan))

    def test_timeout_menyesuaikan_durasi(self):
        pendek = piece_exporter._timeout_export(30.0)
        panjang = piece_exporter._timeout_export(600.0)
        self.assertGreater(panjang, pendek)
        self.assertGreaterEqual(pendek, 600)

    def test_format_progress_termasuk_potongan_nama_elapsed_heartbeat(self):
        teks = piece_exporter._format_progress(
            2, 8, "S07", 65.25, heartbeat=True)
        self.assertIn("potongan 2/8", teks)
        self.assertIn("S07", teks)
        self.assertIn("elapsed", teks)
        self.assertIn("heartbeat", teks)

    def test_skip_potongan_utuh_dan_only_ids(self):
        video = self._buat_video("ada.mp4", 160, 90)
        self._aproval([
            {"id": "S01", "file": video.name, "mulai": 0.0,
             "selesai": 1.0, "durasi": 1.0},
            {"id": "S02", "file": video.name, "mulai": 1.0,
             "selesai": 2.0, "durasi": 1.0},
        ])
        hasil = piece_exporter.ekspor_potongan(
            self.dir, only_ids=["S01"])
        self.assertEqual(hasil["berhasil"], 1)
        out = self.dir / hasil["entries"][0]["file"]
        self.assertTrue(out.is_file())
        with mock.patch.object(
                piece_exporter, "_potong",
                side_effect=AssertionError("potongan utuh tidak boleh diekspor")):
            ulang = piece_exporter.ekspor_potongan(
                self.dir, only_ids=["S01"])
        self.assertEqual(ulang["berhasil"], 1)
        self.assertIn("Dilewati", ulang["entries"][0]["encoding"])

    def test_belum_approve_pesan_jelas(self):
        with self.assertRaisesRegex(
                ValueError, "Belum ada segmen disetujui.*approve"):
            piece_exporter.ekspor_potongan(self.dir)

    def test_reexport_membersihkan_file_basi(self):
        potongan = self.dir / "output" / "potongan"
        potongan.mkdir(parents=True)
        (potongan / "basi.mp4").write_bytes(b"basi")
        (self.dir / "segmen-terpilih.json").write_text(
            '{"terpilih": []}', encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Belum ada segmen disetujui"):
            piece_exporter.ekspor_potongan(self.dir)
        # Folder lama tidak dibersihkan ketika belum ada segmen sah:
        # ini sengaja membatasi pembersihan hanya pada ekspor yang valid.
        self.assertTrue((potongan / "basi.mp4").exists())

    def test_reexport_valid_membersihkan_file_basi(self):
        potongan = self.dir / "output" / "potongan"
        potongan.mkdir(parents=True)
        (potongan / "basi.mp4").write_bytes(b"basi")
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg tidak tersedia")
        video = self._buat_video("horizontal.mp4", 160, 90)
        self._aproval([{
            "id": "S01", "file": video.name, "mulai": 0.0,
            "selesai": 1.0, "durasi": 1.0, "skor": 7,
            "alasan": ["Hook kuat"], "cuplikan": "ucapan contoh",
        }])
        hasil = piece_exporter.ekspor_potongan(self.dir)
        self.assertEqual(hasil["berhasil"], 1)
        self.assertFalse((potongan / "basi.mp4").exists())

    @unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg tidak tersedia")
    def test_potongan_horizontal_dan_vertikal_pertahankan_dimensi(self):
        horizontal = self._buat_video("horizontal.mp4", 160, 90)
        vertikal = self._buat_video("vertikal.mp4", 90, 160)
        ffprobe = shutil.which("ffprobe")
        if not ffprobe:
            self.skipTest("ffprobe tidak tersedia")
        self._aproval([
            {"id": "S01", "file": horizontal.name,
             "mulai": 0.0, "selesai": 1.0, "durasi": 1.0,
             "skor": 8, "alasan": ["Isi"], "cuplikan": "horizontal"},
            {"id": "S02", "file": vertikal.name,
             "mulai": 0.0, "selesai": 1.0, "durasi": 1.0,
             "skor": 9, "alasan": ["CTA"], "cuplikan": "vertikal"},
        ])
        hasil = piece_exporter.ekspor_potongan(self.dir)
        self.assertEqual(hasil["berhasil"], 2)
        manifest = json.loads(
            (self.dir / "output" / "potongan" / "manifest-potongan.json")
            .read_text(encoding="utf-8"))
        self.assertEqual(manifest["jumlah_berhasil"], 2)
        md = (self.dir / "output" / "potongan" / "potongan.md").read_text(
            encoding="utf-8")
        self.assertIn("00:00.000", md)
        self.assertIn("horizontal", md)
        self.assertIn("vertikal", md)
        for entry in manifest["potongan"]:
            video_output = self.dir / entry["file"]
            r = subprocess.run([
                ffprobe, "-v", "error", "-select_streams", "v:0",
                "-show_entries", "stream=width,height",
                "-of", "json", str(video_output),
            ], capture_output=True, text=True, timeout=30, check=True)
            stream = json.loads(r.stdout)["streams"][0]
            if entry["sumber"] == "horizontal.mp4":
                self.assertEqual((stream["width"], stream["height"]), (160, 90))
            else:
                self.assertEqual((stream["width"], stream["height"]), (90, 160))
            data = json.loads(subprocess.run([
                ffprobe, "-v", "error", "-show_entries",
                "stream=codec_type:stream_tags=rotate",
                "-of", "json", str(video_output),
            ], capture_output=True, text=True, timeout=30, check=True).stdout)
            codec_types = [
                stream["codec_type"] for stream in data["streams"]
            ]
            self.assertIn("video", codec_types)
            self.assertIn("audio", codec_types)

    def test_bahan_hilang_dilanjutkan(self):
        if not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg tidak tersedia")
        video = self._buat_video("ada.mp4", 160, 90)
        self._aproval([
            {"id": "S01", "file": "hilang.mp4",
             "mulai": 0.0, "selesai": 1.0, "durasi": 1.0},
            {"id": "S02", "file": video.name,
             "mulai": 0.0, "selesai": 1.0, "durasi": 1.0,
             "cuplikan": "tetap diekspor"},
        ])
        hasil = piece_exporter.ekspor_potongan(self.dir)
        self.assertEqual(hasil["berhasil"], 1)
        self.assertEqual(hasil["gagal"], 1)
        self.assertTrue(any("tidak ditemukan" in x
                            for x in hasil["daftar_gagal"]))


class TestSubmission(ProjectFixture):
    def test_batch_maks_10(self):
        entries = [{"id": f"S{i:02d}", "sumber": "bahan-a.mp4",
                    "file": f"klip-S{i:02d}.mp4", "durasi": 30.0,
                    "mulai": 0.0, "selesai": 30.0, "caption": True}
                   for i in range(1, 26)]
        (self.dir / "output" / "manifest-klip.json").write_text(
            json.dumps(entries), encoding="utf-8")
        info = submission.buat_paket(self.dir)
        self.assertEqual(info["jumlah_batch"], 3)
        daftar = (self.dir / "output" / "paket-pengajuan"
                  / "daftar-url.txt").read_text(encoding="utf-8")
        self.assertEqual(daftar.count("klip-S"), 25)
        self.assertIn("## Batch 3", daftar)
        caption = (self.dir / "output" / "paket-pengajuan"
                   / "caption-S01.txt").read_text(encoding="utf-8")
        self.assertIn("#KapsulIkanGabus", caption)
        self.assertIn("@protabumincareos_", caption)


class TestGuide(ProjectFixture):
    def test_panduan_dari_segmen_terpilih(self):
        kandidat = sel.pilih_kandidat(self.dir)
        target = next(k for k in kandidat if k["file"] == "bahan-b.mp4")
        sel.setujui(self.dir, [target["id"]])
        out = guide.buat_panduan(self.dir)
        teks = out.read_text(encoding="utf-8")
        self.assertIn("bahan-b.mp4", teks)
        self.assertIn("00:40.00", teks)          # mulai 40 detik
        self.assertIn("detik 40.0 sampai 70.0", teks)
        self.assertIn("#KapsulIkanGabus", teks)
        self.assertIn("CapCut", teks)

    def test_panduan_caption_mati(self):
        (self.dir / "project.yaml").write_text(
            'nama: "Project Tes"\nrender:\n  caption: false\n',
            encoding="utf-8")
        kandidat = sel.pilih_kandidat(self.dir)
        sel.setujui(self.dir, [kandidat[0]["id"]])
        teks = guide.buat_panduan(self.dir).read_text(encoding="utf-8")
        self.assertIn("JANGAN tambah caption", teks)


class TestPengaturanCaption(ProjectFixture):
    def test_default_nyala(self):
        self.assertTrue(assembler.pengaturan_caption(self.dir))

    def test_yaml_mati(self):
        (self.dir / "project.yaml").write_text(
            'nama: "Project Tes"\nrender:\n  caption: false\n',
            encoding="utf-8")
        self.assertFalse(assembler.pengaturan_caption(self.dir))

    def test_override_menang(self):
        (self.dir / "project.yaml").write_text(
            'nama: "Project Tes"\nrender:\n  caption: false\n',
            encoding="utf-8")
        self.assertTrue(assembler.pengaturan_caption(self.dir, override=True))
        self.assertFalse(assembler.pengaturan_caption(self.dir, override=False))


class TestGeminiClient(unittest.TestCase):
    def _tulis_config(self, isi: str) -> Path:
        d = Path(tempfile.mkdtemp(prefix="clippro-gemini-"))
        p = d / "config.yaml"
        p.write_text(isi, encoding="utf-8")
        self.addCleanup(shutil.rmtree, d, True)
        return p

    def test_baca_dari_config(self):
        p = self._tulis_config(
            "gemini:\n  enabled: false\n  api_key: 'kunci-file'\n"
            "  model: model-file\n")
        with mock.patch.dict(os.environ,
                             {"GEMINI_API_KEY": "", "GEMINI_MODEL": ""}):
            cfg = gemini_client.muat_pengaturan(p)
        self.assertEqual(cfg, {"enabled": False, "api_key": "kunci-file",
                               "model": "model-file"})

    def test_env_menimpa_config(self):
        p = self._tulis_config(
            "gemini:\n  api_key: 'kunci-file'\n  model: model-file\n")
        with mock.patch.dict(os.environ,
                             {"GEMINI_API_KEY": "kunci-env",
                              "GEMINI_MODEL": "model-env"}):
            cfg = gemini_client.muat_pengaturan(p)
        self.assertEqual(cfg["api_key"], "kunci-env")
        self.assertEqual(cfg["model"], "model-env")
        self.assertTrue(cfg["enabled"])

    def test_default_tanpa_file(self):
        with mock.patch.dict(os.environ,
                             {"GEMINI_API_KEY": "", "GEMINI_MODEL": ""}):
            cfg = gemini_client.muat_pengaturan(Path("/tidak/ada/config.yaml"))
        self.assertEqual(cfg["api_key"], "")
        self.assertEqual(cfg["model"], gemini_client.MODEL_DEFAULT)
        self.assertTrue(cfg["enabled"])

    def test_tanpa_kunci_analisa_tetap_jalan(self):
        with mock.patch.object(gemini_client, "muat_pengaturan",
                               return_value={"enabled": True, "api_key": "",
                                             "model": "x"}):
            aturan = brief_analyzer.perkaya_gemini("brief apa pun", {"do": []})
        self.assertNotIn("gemini", aturan)


class TestGeminiDiSelector(ProjectFixture):
    def test_angle_dan_persona_gemini_ikut_menilai(self):
        aturan = json.loads(json.dumps(self.aturan))
        aturan["gemini"] = {
            "angle_wajib": ["testimoni ibu menyusui"],
            "keyword_persona": ["ibu muda galau"],
        }
        angle, persona = sel.himpunan_skor(aturan)
        self.assertIn("menyusui", angle)
        self.assertIn("galau", persona)

        segs = buat_segs([
            (0.0, 30.0, "protabumin careos kapsul ikan gabus testimoni "
                        "ibu menyusui yang galau soal pemulihan"),
        ])
        kata = sel.ratakan_kata(segs)
        frasa = sel.kata_kunci_produk(aturan)
        dengan = sel.nilai_kandidat(kata, 0.0, 30.0, aturan, frasa,
                                    angle, persona)
        tanpa = sel.nilai_kandidat(kata, 0.0, 30.0, aturan, frasa,
                                   sel.kata_angle(aturan), None)
        self.assertGreater(dengan["skor"], tanpa["skor"])
        self.assertTrue(any("Persona cocok" in a for a in dengan["alasan"]))


if __name__ == "__main__":
    unittest.main()
