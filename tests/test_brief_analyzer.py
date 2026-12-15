import unittest

import brief_analyzer
import segment_selector


class TestBriefAnalyzer(unittest.TestCase):
    def test_extracts_campaign_product_and_hook_requirements(self):
        brief = """
Durasi konten: 15-90 detik
HOOK WAJIB
"Niken Salindry, sinden cilik yang sudah manggung sejak kelas 2 SD."
Pembahasan produk harus ada di bagian akhir video dengan durasi minimal 6-10 detik.
Tampilkan produk yang sesuai pembahasan: Ozzaskin Level Up Whitening Sunscreen SPF 40 PA+++ dan/atau Ozzaskin Glow Set Whitening Spray 5 in 1. Jangan hard sell atau menambahkan klaim produk di luar materi.
JANGAN mengubah konteks podcast, membuat narasi provokatif/clickbait, membahas brand kompetitor, memakai footage influencer lain, memakai wajah anak orang lain.
Momen wajib: latar belakang keluarga seni dan mulai tampil sejak kecil; pengalaman kerja, sekolah, atau rencana kuliah.
DILARANG menggunakan AI/Opus Clip editing software.
"""

        rules = brief_analyzer.analisa_pola(brief)

        self.assertEqual(rules["durasi_detik"], {"min": 15, "maks": 90})
        self.assertTrue(rules["produk_wajib_dibahas"])
        self.assertEqual(rules["produk_posisi"], "akhir")
        self.assertEqual(rules["produk_durasi_detik"], {"min": 6, "maks": 10})
        self.assertEqual(
            rules["produk_nama"],
            [
                "Ozzaskin Level Up Whitening Sunscreen SPF 40 PA+++",
                "Ozzaskin Glow Set Whitening Spray 5 in 1",
            ])
        self.assertEqual(
            rules["hook_wajib"],
            "Niken Salindry, sinden cilik yang sudah manggung sejak kelas 2 SD.")
        self.assertEqual(rules["peringatan"][0]["kode"], "larangan_ai")
        self.assertTrue(rules["hard_selling_dilarang"])
        self.assertIn("ubah_konteks", [x["kode"] for x in rules["larangan"]])
        self.assertIn("bahas_kompetitor", [x["kode"] for x in rules["larangan"]])
        self.assertIn("hook_menyerang_vulgar_sensitif",
                      [x["kode"] for x in rules["larangan"]])
        self.assertIn("clickbait_berlebihan",
                      [x["kode"] for x in rules["larangan"]])
        self.assertTrue(rules["momen_wajib"])
        product_keywords = segment_selector.kata_kunci_produk(rules)
        self.assertIn(
            "ozzaskin level up whitening sunscreen spf 40 pa+++".split(),
            product_keywords)

    def test_extracts_products_from_bullet_section(self):
        rules = brief_analyzer.analisa_pola(
            "Produk yang ditampilkan:\n"
            "- Produk Pertama.\n"
            "- Produk Kedua.\n")

        self.assertEqual(rules["produk_nama"], ["Produk Pertama", "Produk Kedua"])

    def test_exact_ozzaskin_moment_line_is_split_into_nine_items(self):
        brief = (
            "Momen wajib: dimasukkan: kapok pacaran, tidak punya teman dekat, "
            "laki-laki segan mendekati, masa kecil ikut ayah mendalang, "
            "fans datang naik bus, syarat makeup, jadwal sekolah fleksibel, "
            "lagu Negoro Angin di akhir, product shot mengikuti pembahasan Vior."
        )

        rules = brief_analyzer.analisa_pola(brief)

        self.assertEqual(rules["momen_wajib"], [
            "kapok pacaran",
            "tidak punya teman dekat",
            "laki-laki segan mendekati",
            "masa kecil ikut ayah mendalang",
            "fans datang naik bus",
            "syarat makeup",
            "jadwal sekolah fleksibel",
            "lagu Negoro Angin di akhir",
            "product shot mengikuti pembahasan Vior",
        ])


if __name__ == "__main__":
    unittest.main()
