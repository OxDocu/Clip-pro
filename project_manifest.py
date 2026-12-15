"""Manifest project campaign (Clippo).

Satu project = satu file project.yaml yang meniru struktur halaman
campaign Clippo: Sumber dan Bahan Video, Brief, Hashtag, Tag, Produk,
dan aset pendukung (logo, surat izin).

Contoh:

    nama: "ProtaBumin x Vior"
    platform: [tiktok]
    bahasa: id
    sumber:
      - nama: "Video utama"
        url: "https://www.youtube.com/watch?v=..."
        wajib: true
        gabung: false        # false = jangan dicampur sumber lain
    brief:
      file: brief.txt        # teks brief lokal, ATAU
      url: ""                # link Google Sheet/Dokumen berisi brief
    posting:
      hashtags: ["#contoh"]
      tags: ["@brand"]
      produk:
        nama: "Nama Produk"
        link: "https://vt.tokopedia.com/..."
        wajib_disebut: true
    aset:
      - nama: "Logo brand"
        url: "https://drive.google.com/file/d/.../view"
      - nama: "Surat Izin Clip"
        url: "https://drive.google.com/file/d/.../view"
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any

import yaml


VERSI_SKEMA = 2

KODE_LARANGAN_Dikenal = {
    "ai_editing",
    "reupload_tanpa_edit",
    "sebut_angka",
    "overclaim",
    "brand_lain_tampil",
    "bahas_kompetitor",
    "ubah_konteks",
    "hook_menyerang_vulgar_sensitif",
    "gosip_sensitif",
    "footage_di_luar_materi",
    "wajah_anak_orang_lain",
    "clickbait_berlebihan",
    "bot_view_boosting",
    "konten_terlarang_platform",
    "narasi_negatif_fisik",
    "klaim_tanpa_bukti",
}

PERAN_BAHAN_Dikenal = {
    "hook", "isi", "cta", "b_roll", "testimoni", "produk_akhir",
    "footage_wajib", "poster", "logo", "qr", "brief", "surat_izin",
    "umum",
}
JENIS_BAHAN_Dikenal = {
    "zodia_folder", "zodia_file", "drive_folder", "drive_file",
    "youtube", "tiktok", "instagram", "google_doc", "google_sheet",
    "file_langsung", "lokal",
}
CARA_PAKAI_Dikenal = {
    "transkrip_dan_pilih_segmen", "aset_utuh", "pilih_satu",
    "dokumen", "abaikan",
}
POSISI_PRODUK_Dikenal = {"awal", "akhir", "bebas"}
HARD_SELLING_Dikenal = {"wajib", "dilarang", "bebas"}
AI_EDITING_Dikenal = {
    "dilarang", "boleh_caption_saja", "boleh", "tidak_disebut",
}


@dataclass
class Sumber:
    nama: str
    url: str = ""
    path: str = ""           # file lokal (kalau bukan link)
    wajib: bool = True
    gabung: bool = True      # boleh digabung dengan sumber lain dalam 1 klip


@dataclass
class Produk:
    nama: str = ""
    link: str = ""
    wajib_disebut: bool = False
    alias: list[str] = field(default_factory=list)
    wajib_tampil: bool = False
    wajib_dibahas: bool = False
    posisi: str = ""
    masuk_maks_detik: int | None = None
    durasi_min_detik: int | None = None
    durasi_maks_detik: int | None = None
    hard_selling: str = "bebas"


@dataclass
class Bayaran:
    jenis: str = ""
    nilai: str | int | float = ""
    klaim_maks_views: int | None = None
    sisa_budget_persen: float | None = None


@dataclass
class Durasi:
    min: int | None = None
    maks: int | None = None


@dataclass
class Kualitas:
    resolusi_min: str = ""
    rasio: str = ""
    subtitle: bool = False
    watermark_logo: bool = False


@dataclass
class Campaign:
    nama: str = ""
    url: str = ""
    platform: list[str] = field(default_factory=lambda: ["tiktok"])
    bahasa: str = "id"
    kategori: str = ""
    mulai: str = ""
    berakhir: str = ""
    bayaran: Bayaran = field(default_factory=Bayaran)
    durasi_detik: Durasi = field(default_factory=Durasi)
    kualitas: Kualitas = field(default_factory=Kualitas)
    ai_editing: str = "tidak_disebut"
    keranjang_kuning: bool = False
    keranjang_kuning_min_hari: int | None = None
    cta: str = ""
    spark_code: str = ""
    qr_wajib: bool = False


@dataclass
class Hook:
    maks_detik: int | None = None
    wajib_persis: str = ""
    alternatif: list[str] = field(default_factory=list)
    sumber: str = ""


@dataclass
class Bahan:
    id: str = ""
    nama: str = ""
    peran: str = "umum"
    jenis: str = ""
    url: str = ""
    path: str = ""
    wajib: bool = False
    gabung: bool = True
    cara_pakai: str = ""
    kelompok: str = ""
    subfolder: list[str] = field(default_factory=list)
    angle: str = ""
    key_message: str = ""
    timecode_penting: list[str] = field(default_factory=list)
    perkiraan_ukuran_mb: float | None = None
    catatan: str = ""


@dataclass
class Larangan:
    kode: str = ""
    teks: str = ""
    aksi: str = ""


@dataclass
class Aturan:
    wajib: list[str] = field(default_factory=list)
    momen_wajib: list[str] = field(default_factory=list)
    larangan: list[Larangan] = field(default_factory=list)
    do: list[str] = field(default_factory=list)
    dont: list[str] = field(default_factory=list)


@dataclass
class Posting:
    hashtags: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    caption_wajib: str = ""


@dataclass
class SyaratSubmit:
    min_followers: int | None = None
    min_views: int | None = None
    min_like_rate_persen: float | None = None
    retensi_hari: int | None = None


@dataclass
class Brief:
    teks: str = ""
    file: str = ""
    url: str = ""


@dataclass
class Manifest:
    nama: str
    folder: Path
    platform: list = field(default_factory=lambda: ["tiktok"])
    bahasa: str = "id"
    sumber: list = field(default_factory=list)      # list[Sumber]
    # Skema v2: model terstruktur, tetap sinkron dengan atribut lama.
    versi_skema: int = 1
    campaign: Campaign = field(default_factory=Campaign)
    produk: Produk = field(default_factory=Produk)
    hook: Hook = field(default_factory=Hook)
    bahan: list[Bahan] = field(default_factory=list)
    aturan: Aturan = field(default_factory=Aturan)
    posting_v2: Posting = field(default_factory=Posting)
    syarat_submit: SyaratSubmit = field(default_factory=SyaratSubmit)
    checklist: list[Any] = field(default_factory=list)
    perlu_cek_manual: list[Any] = field(default_factory=list)
    brief_v2: Brief = field(default_factory=Brief)
    render: dict[str, Any] = field(default_factory=lambda: {"caption": True})
    brief_file: str = ""
    brief_url: str = ""
    hashtags: list = field(default_factory=list)
    tags: list = field(default_factory=list)
    aset: list = field(default_factory=list)        # list[dict nama/url/path]
    render_caption: bool = True   # render.caption di yaml; matikan bila
                                  # bahan sudah ada caption bakarnya

    @property
    def dir_bahan(self) -> Path:
        return self.folder / "bahan"

    @property
    def dir_aset(self) -> Path:
        return self.folder / "aset"

    @property
    def dir_output(self) -> Path:
        return self.folder / "output"

    def siapkan_folder(self) -> None:
        for d in (self.dir_bahan, self.dir_aset, self.dir_output):
            d.mkdir(parents=True, exist_ok=True)


def muat_manifest(path_yaml: str | Path) -> Manifest:
    path_yaml = Path(path_yaml)
    data = yaml.safe_load(path_yaml.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError("project.yaml harus berupa mapping YAML")

    versi = int(data.get("versi_skema", 1) or 1)
    campaign_data = data.get("campaign") if isinstance(data.get("campaign"), dict) else {}

    nama = str(campaign_data.get("nama") or data.get("nama") or "").strip()

    platform = campaign_data.get("platform", data.get("platform") or ["tiktok"])
    if not isinstance(platform, list):
        platform = [str(platform)]

    bayaran_data = campaign_data.get("bayaran") or {}
    bayaran = Bayaran(
        jenis=str(bayaran_data.get("jenis") or ""),
        nilai=bayaran_data.get("nilai", ""),
        klaim_maks_views=bayaran_data.get("klaim_maks_views"),
        sisa_budget_persen=bayaran_data.get("sisa_budget_persen"),
    )
    durasi_data = campaign_data.get("durasi_detik") or {}
    durasi = Durasi(
        min=durasi_data.get("min"),
        maks=durasi_data.get("maks"),
    )
    kualitas_data = campaign_data.get("kualitas") or {}
    kualitas = Kualitas(
        resolusi_min=str(kualitas_data.get("resolusi_min") or ""),
        rasio=str(kualitas_data.get("rasio") or ""),
        subtitle=bool(kualitas_data.get("subtitle", False)),
        watermark_logo=bool(kualitas_data.get("watermark_logo", False)),
    )
    campaign = Campaign(
        nama=nama,
        url=str(campaign_data.get("url") or ""),
        platform=[str(x) for x in platform],
        bahasa=str(campaign_data.get("bahasa") or data.get("bahasa") or "id"),
        kategori=str(campaign_data.get("kategori") or ""),
        mulai=str(campaign_data.get("mulai") or ""),
        berakhir=str(campaign_data.get("berakhir") or ""),
        bayaran=bayaran,
        durasi_detik=durasi,
        kualitas=kualitas,
        ai_editing=str(campaign_data.get("ai_editing") or "tidak_disebut"),
        keranjang_kuning=bool(campaign_data.get("keranjang_kuning", False)),
        keranjang_kuning_min_hari=campaign_data.get("keranjang_kuning_min_hari"),
        cta=str(campaign_data.get("cta") or ""),
        spark_code=str(campaign_data.get("spark_code") or ""),
        qr_wajib=bool(campaign_data.get("qr_wajib", False)),
    )

    produk_data = data.get("produk") if isinstance(data.get("produk"), dict) else {}
    posting_data = data.get("posting") if isinstance(data.get("posting"), dict) else {}
    produk_posting = posting_data.get("produk") if isinstance(posting_data.get("produk"), dict) else {}
    # Field produk v2 lebih lengkap; posting.produk lama menjadi fallback.
    gabungan_produk = dict(produk_posting)
    gabungan_produk.update(produk_data)
    produk = Produk(
        nama=str(gabungan_produk.get("nama") or ""),
        link=str(gabungan_produk.get("link") or ""),
        wajib_disebut=bool(gabungan_produk.get("wajib_disebut", False)),
        alias=list(gabungan_produk.get("alias") or []),
        wajib_tampil=bool(gabungan_produk.get("wajib_tampil", False)),
        wajib_dibahas=bool(gabungan_produk.get("wajib_dibahas",
                                                gabungan_produk.get("wajib_disebut", False))),
        posisi=str(gabungan_produk.get("posisi") or ""),
        masuk_maks_detik=gabungan_produk.get("masuk_maks_detik"),
        durasi_min_detik=gabungan_produk.get("durasi_min_detik"),
        durasi_maks_detik=gabungan_produk.get("durasi_maks_detik"),
        hard_selling=str(gabungan_produk.get("hard_selling") or "bebas"),
    )

    hook_data = data.get("hook") if isinstance(data.get("hook"), dict) else {}
    hook = Hook(
        maks_detik=hook_data.get("maks_detik"),
        wajib_persis=str(hook_data.get("wajib_persis") or ""),
        alternatif=list(hook_data.get("alternatif") or []),
        sumber=str(hook_data.get("sumber") or ""),
    )

    def infer_peran(nama: str) -> str:
        n = (nama or "").lower()
        if "__produk" in n or "__produk__" in n:
            return "produk_akhir"
        if "__general" in n or "general" in n and ("zodia" in n or "footage" in n):
            return "isi"
        if "footage wajib" in n or "footage_wajib" in n:
            return "footage_wajib"
        if "podcast" in n or "video panjang" in n:
            return "isi"
        if "produk akhir" in n or "product end" in n:
            return "produk_akhir"
        if "testimoni" in n or "testimonial" in n:
            return "testimoni"
        if "b-roll" in n or "broll" in n or "footage" in n:
            return "b_roll"
        if "hook" in n:
            return "hook"
        if "cta" in n or "ajakan" in n:
            return "cta"
        if "isi" in n or "konten" in n or "video" in n:
            return "isi"
        if "logo" in n:
            return "logo"
        if "poster" in n:
            return "poster"
        if "surat izin" in n or "izin" in n:
            return "surat_izin"
        if "qr" in n:
            return "qr"
        return "umum"

    bahan: list[Bahan] = []
    bahan_data = data.get("bahan") if isinstance(data.get("bahan"), list) else None
    if bahan_data is not None:
        for index, item in enumerate(bahan_data, 1):
            if not isinstance(item, dict):
                raise ValueError(f"bahan ke-{index} harus berupa mapping")
            nama_item = str(item.get("nama") or "")
            subfolder_item = " ".join(str(x) for x in (item.get("subfolder") or []))
            peran_item = str(item.get("peran") or "").strip()
            if not peran_item:
                peran_item = infer_peran(f"{nama_item} {subfolder_item}")
            bahan.append(Bahan(
                id=str(item.get("id") or f"B{index:02d}"),
                nama=nama_item,
                peran=peran_item,
                jenis=str(item.get("jenis") or ""),
                url=str(item.get("url") or ""),
                path=str(item.get("path") or ""),
                wajib=bool(item.get("wajib", False)),
                gabung=bool(item.get("gabung", True)),
                cara_pakai=str(item.get("cara_pakai") or ""),
                kelompok=str(item.get("kelompok") or ""),
                subfolder=list(item.get("subfolder") or []),
                angle=str(item.get("angle") or ""),
                key_message=str(item.get("key_message") or ""),
                timecode_penting=list(item.get("timecode_penting") or []),
                perkiraan_ukuran_mb=item.get("perkiraan_ukuran_mb"),
                catatan=str(item.get("catatan") or ""),
            ))
    else:
        sumber_raw = data.get("sumber") or []
        aset_raw = data.get("aset") or []
        for index, item in enumerate(sumber_raw, 1):
            if not isinstance(item, dict):
                continue
            nama_bahan = str(item.get("nama") or "")
            bahan.append(Bahan(
                id=f"S{index:02d}", nama=nama_bahan,
                peran=infer_peran(nama_bahan),
                jenis="",
                url=str(item.get("url") or ""), path=str(item.get("path") or ""),
                wajib=bool(item.get("wajib", True)),
                gabung=bool(item.get("gabung", True)),
                cara_pakai="transkrip_dan_pilih_segmen",
            ))
        for index, item in enumerate(aset_raw, 1):
            if not isinstance(item, dict):
                continue
            nama_aset = str(item.get("nama") or "")
            bahan.append(Bahan(
                id=f"A{index:02d}", nama=nama_aset,
                peran=infer_peran(nama_aset),
                url=str(item.get("url") or ""), path=str(item.get("path") or ""),
                wajib=bool(item.get("wajib", False)),
                cara_pakai="aset_utuh",
            ))

    sumber = [
        Sumber(nama=b.nama, url=b.url, path=b.path, wajib=b.wajib, gabung=b.gabung)
        for b in bahan
    ]
    aset = [
        {"nama": b.nama, "url": b.url, "path": b.path}
        for b in bahan
        if b.peran in {"poster", "logo", "qr", "surat_izin", "brief", "footage_wajib",
                        "b_roll", "testimoni", "produk_akhir"}
    ]

    brief_data = data.get("brief") or {}
    if isinstance(brief_data, str):
        brief_data = {"teks": brief_data}
    if not isinstance(brief_data, dict):
        brief_data = {}
    brief_v2 = Brief(
        teks=str(brief_data.get("teks") or ""),
        file=str(brief_data.get("file") or ""),
        url=str(brief_data.get("url") or ""),
    )

    aturan_data = data.get("aturan") if isinstance(data.get("aturan"), dict) else {}
    larangan = []
    for item in aturan_data.get("larangan") or []:
        if isinstance(item, dict):
            larangan.append(Larangan(
                kode=str(item.get("kode") or ""),
                teks=str(item.get("teks") or item.get("pesan") or ""),
                aksi=str(item.get("aksi") or ""),
            ))
        elif isinstance(item, str):
            larangan.append(Larangan(kode=item))
    aturan = Aturan(
        wajib=list(aturan_data.get("wajib") or []),
        momen_wajib=list(aturan_data.get("momen_wajib") or []),
        larangan=larangan,
        do=list(aturan_data.get("do") or []),
        dont=list(aturan_data.get("dont") or []),
    )

    posting = Posting(
        hashtags=list(posting_data.get("hashtags") or []),
        tags=list(posting_data.get("tags") or []),
        caption_wajib=str(posting_data.get("caption_wajib") or ""),
    )
    syarat_data = data.get("syarat_submit") if isinstance(data.get("syarat_submit"), dict) else {}
    syarat = SyaratSubmit(
        min_followers=syarat_data.get("min_followers"),
        min_views=syarat_data.get("min_views"),
        min_like_rate_persen=syarat_data.get("min_like_rate_persen"),
        retensi_hari=syarat_data.get("retensi_hari"),
    )
    render_data = data.get("render") if isinstance(data.get("render"), dict) else {}
    if not render_data:
        render_data = {"caption": True}

    return Manifest(
        nama=nama,
        folder=path_yaml.parent,
        platform=campaign.platform,
        bahasa=campaign.bahasa,
        sumber=sumber,
        versi_skema=versi,
        campaign=campaign,
        produk=produk,
        hook=hook,
        bahan=bahan,
        aturan=aturan,
        posting_v2=posting,
        syarat_submit=syarat,
        checklist=list(data.get("checklist") or []),
        perlu_cek_manual=list(data.get("perlu_cek_manual") or []),
        brief_v2=brief_v2,
        render=render_data,
        brief_file=brief_v2.file,
        brief_url=brief_v2.url,
        hashtags=posting.hashtags,
        tags=posting.tags,
        aset=aset,
        render_caption=bool(render_data.get("caption", True)),
    )


TEMPLATE = """\
versi_skema: 2
campaign:
  nama: "{nama}"
  url: ""
  platform: [tiktok]
  bahasa: id
  kategori: ""
  mulai: ""
  berakhir: ""
  bayaran:
    jenis: ""
    nilai: ""
    klaim_maks_views: null
    sisa_budget_persen: null
  durasi_detik:
    min: null
    maks: null
  kualitas:
    resolusi_min: ""
    rasio: ""
    subtitle: false
    watermark_logo: false
  ai_editing: tidak_disebut
  keranjang_kuning: false
  keranjang_kuning_min_hari: null
  cta: ""
  spark_code: ""
  qr_wajib: false

produk:
  nama: ""
  alias: []
  link: ""
  wajib_tampil: false
  wajib_dibahas: false
  posisi: bebas
  masuk_maks_detik: null
  durasi_min_detik: null
  durasi_maks_detik: null
  hard_selling: bebas

hook:
  maks_detik: null
  wajib_persis: ""
  alternatif: []
  sumber: ""

bahan:
  - id: "B01"
    nama: "Video utama"
    peran: isi
    jenis: ""
    url: ""
    path: ""
    wajib: false
    gabung: true
    cara_pakai: transkrip_dan_pilih_segmen
    kelompok: ""
    subfolder: []
    angle: ""
    key_message: ""
    timecode_penting: []
    perkiraan_ukuran_mb: null
    catatan: ""

aturan:
  wajib: []
  momen_wajib: []
  larangan: []
  do: []
  dont: []

posting:
  hashtags: []
  tags: []
  caption_wajib: ""

syarat_submit:
  min_followers: null
  min_views: null
  min_like_rate_persen: null
  retensi_hari: null

checklist: []
perlu_cek_manual: []

brief:
  teks: ""
  file: brief.txt
  url: ""

# Matikan caption hanya bila bahan sudah punya subtitle/caption bakar.
render:
  caption: true
"""


def buat_template(folder: str | Path, nama: str) -> Path:
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / "project.yaml"
    if target.exists():
        raise FileExistsError(f"Sudah ada: {target}")
    target.write_text(TEMPLATE.format(nama=nama), encoding="utf-8")
    (folder / "brief.txt").write_text("", encoding="utf-8")
    return target


def _peringatan(kode: str, pesan: str, level: str = "keras") -> dict:
    return {"level": level, "kode": kode, "pesan": pesan}


def validasi_manifest(manifest: Manifest, data_yaml: dict | None = None) -> list[dict]:
    """Validasi v2; kompatibel dengan manifest lama dan tidak membuang field."""
    hasil: list[dict] = []
    nama = str(manifest.campaign.nama or manifest.nama or "").strip()
    platform = manifest.campaign.platform or manifest.platform
    if not nama:
        hasil.append(_peringatan("nama_kosong", "Nama campaign/campaign.nama wajib diisi"))
    if not platform:
        hasil.append(_peringatan("platform_kosong", "Platform campaign/platform wajib diisi"))

    durasi = manifest.campaign.durasi_detik
    if durasi.min is None or durasi.maks is None:
        hasil.append(_peringatan(
            "durasi_kosong",
            "Durasi campaign.durasi_detik min/maks wajib diisi",
        ))

    wajib = [b for b in manifest.bahan if b.wajib]
    if not wajib:
        hasil.append(_peringatan(
            "bahan_wajib_kosong",
            "Tidak ada bahan wajib yang ditandai",
        ))
    for bahan in wajib:
        if not (str(bahan.url or "").strip() or str(bahan.path or "").strip()):
            hasil.append(_peringatan(
                "bahan_wajib_tanpa_lokasi",
                f"Bahan wajib '{bahan.nama or bahan.id}' belum punya url atau path",
            ))

    produk = manifest.produk
    if produk.wajib_tampil or produk.wajib_dibahas:
        timing_jelas = bool(
            produk.posisi in POSISI_PRODUK_Dikenal
            and (
                produk.posisi != ""
                or produk.masuk_maks_detik is not None
                or produk.durasi_min_detik is not None
                or produk.durasi_maks_detik is not None
            )
        )
        if not produk.posisi:
            timing_jelas = False
        if not timing_jelas:
            hasil.append(_peringatan(
                "produk_wajib_timing_tidak_jelas",
                "Produk wajib tampil/dibahas tetapi posisi atau timing masuk belum jelas",
            ))

    if manifest.campaign.ai_editing == "dilarang" and manifest.render_caption:
        hasil.append(_peringatan(
            "ai_editing_caption_bakar",
            "ai_editing dilarang tetapi render.caption dipilih aktif",
        ))
    if manifest.campaign.keranjang_kuning and manifest.campaign.keranjang_kuning_min_hari is None:
        hasil.append(_peringatan(
            "keranjang_kuning_min_hari",
            "Keranjang kuning aktif tetapi keranjang_kuning_min_hari kosong",
        ))

    brief_text = ""
    if manifest.brief_v2.teks:
        brief_text = manifest.brief_v2.teks
    elif manifest.brief_file:
        p = manifest.folder / manifest.brief_file
        if p.exists():
            brief_text = p.read_text(encoding="utf-8")
    if not brief_text and (manifest.folder / "brief.txt").exists():
        brief_text = (manifest.folder / "brief.txt").read_text(encoding="utf-8")
    if ("hashtag" in brief_text.lower()) and not manifest.posting_v2.hashtags:
        hasil.append(_peringatan(
            "hashtag_kosong",
            "Brief mewajibkan/membahas hashtag tetapi posting.hashtags kosong",
        ))

    for item in manifest.perlu_cek_manual:
        teks = item.get("teks") if isinstance(item, dict) else str(item)
        hasil.append(_peringatan(
            "perlu_cek_manual",
            f"Perlu cek manual belum diakui operator: {teks}",
            "keras",
        ))

    for larangan in manifest.aturan.larangan:
        if larangan.kode and larangan.kode not in KODE_LARANGAN_Dikenal:
            hasil.append(_peringatan(
                "kode_larangan_tidak_dikenal",
                f"Kode larangan tidak dikenal: {larangan.kode}",
                "peringatan",
            ))

    if data_yaml is None:
        return hasil

    top_known = {
        "versi_skema", "nama", "platform", "bahasa", "campaign", "produk",
        "hook", "bahan", "aturan", "posting", "syarat_submit", "checklist",
        "perlu_cek_manual", "brief", "render", "sumber", "aset",
    }
    for field in data_yaml:
        if field not in top_known:
            hasil.append(_peringatan(
                "field_tidak_dikenal",
                f"Field project.yaml tidak dikenal: {field}",
                "peringatan",
            ))

    campaign_data = data_yaml.get("campaign")
    if isinstance(campaign_data, dict):
        ai_editing = campaign_data.get("ai_editing")
        if ai_editing not in (None, "") and ai_editing not in AI_EDITING_Dikenal:
            hasil.append(_peringatan(
                "field_tidak_dikenal",
                f"Nilai campaign.ai_editing tidak dikenal: {ai_editing}",
                "peringatan",
            ))
        bayaran_data = campaign_data.get("bayaran")
        if isinstance(bayaran_data, dict) and bayaran_data.get("jenis") not in (None, "", "cpm", "per_video"):
            hasil.append(_peringatan(
                "field_tidak_dikenal",
                f"Nilai campaign.bayaran.jenis tidak dikenal: {bayaran_data.get('jenis')}",
                "peringatan",
            ))

    produk_data = data_yaml.get("produk")
    if isinstance(produk_data, dict):
        posisi = produk_data.get("posisi")
        if posisi not in (None, "") and posisi not in POSISI_PRODUK_Dikenal:
            hasil.append(_peringatan(
                "field_tidak_dikenal",
                f"Nilai produk.posisi tidak dikenal: {posisi}",
                "peringatan",
            ))
        hard_selling = produk_data.get("hard_selling")
        if hard_selling not in (None, "") and hard_selling not in HARD_SELLING_Dikenal:
            hasil.append(_peringatan(
                "field_tidak_dikenal",
                f"Nilai produk.hard_selling tidak dikenal: {hard_selling}",
                "peringatan",
            ))

    bahan_data = data_yaml.get("bahan")
    if isinstance(bahan_data, list):
        for index, item in enumerate(bahan_data, 1):
            if not isinstance(item, dict):
                continue
            peran = item.get("peran")
            wajib_bahan = bool(item.get("wajib", False))
            if peran not in (None, "") and peran not in PERAN_BAHAN_Dikenal:
                hasil.append(_peringatan(
                    "field_tidak_dikenal",
                    f"Peran bahan ke-{index} tidak dikenal: {peran}",
                    "keras" if wajib_bahan else "peringatan",
                ))
            if wajib_bahan and not str(peran or "").strip():
                hasil.append(_peringatan(
                    "bahan_wajib_peran_kosong",
                    f"Bahan wajib ke-{index} belum memiliki peran",
                    "keras",
                ))
            jenis = item.get("jenis")
            if jenis not in (None, "") and jenis not in JENIS_BAHAN_Dikenal:
                hasil.append(_peringatan(
                    "field_tidak_dikenal",
                    f"Jenis bahan ke-{index} tidak dikenal: {jenis}",
                    "keras" if wajib_bahan else "peringatan",
                ))
            if wajib_bahan and not str(jenis or "").strip():
                hasil.append(_peringatan(
                    "bahan_wajib_jenis_kosong",
                    f"Bahan wajib ke-{index} belum memiliki jenis link",
                    "keras",
                ))
            cara_pakai = item.get("cara_pakai")
            if cara_pakai not in (None, "") and cara_pakai not in CARA_PAKAI_Dikenal:
                hasil.append(_peringatan(
                    "field_tidak_dikenal",
                    f"Cara pakai bahan ke-{index} tidak dikenal: {cara_pakai}",
                    "keras" if wajib_bahan else "peringatan",
                ))
            if wajib_bahan and not str(cara_pakai or "").strip():
                hasil.append(_peringatan(
                    "bahan_wajib_cara_pakai_kosong",
                    f"Bahan wajib ke-{index} belum memiliki cara pakai",
                    "keras",
                ))
    return hasil


# Nama API yang singkat untuk test dan integrasi.
def validasi_project(folder: str | Path) -> list[dict]:
    folder = Path(folder)
    manifest = muat_manifest(folder / "project.yaml")
    data = yaml.safe_load((folder / "project.yaml").read_text(
        encoding="utf-8")) or {}
    return validasi_manifest(manifest, data)


validate_manifest = validasi_manifest
validate_project = validasi_project


def isi_skema_v2_dari_brief(data: dict, teks: str) -> dict:
    """Isi hanya field v2 yang kosong; field manual tidak pernah ditimpa."""
    import brief_analyzer

    data = dict(data)
    aturan = brief_analyzer.analisa_pola(teks)
    campaign = dict(data.get("campaign") or {})
    durasi = dict(campaign.get("durasi_detik") or {})
    if durasi.get("min") in (None, "") and aturan.get("durasi_detik", {}).get("min") is not None:
        durasi["min"] = aturan["durasi_detik"]["min"]
    if durasi.get("maks") in (None, "") and aturan.get("durasi_detik", {}).get("maks") is not None:
        durasi["maks"] = aturan["durasi_detik"]["maks"]
    if durasi:
        campaign["durasi_detik"] = durasi
    lower = teks.lower()
    if not campaign.get("ai_editing") or campaign.get("ai_editing") == "tidak_disebut":
        if "dilarang" in lower and ("ai editing" in lower or "software ai" in lower
                                    or "opus clip" in lower):
            campaign["ai_editing"] = "dilarang"
        elif "caption saja" in lower or "caption caption" in lower:
            campaign["ai_editing"] = "boleh_caption_saja"
    if not campaign.get("keranjang_kuning") and "keranjang kuning" in lower:
        campaign["keranjang_kuning"] = True
    if campaign.get("keranjang_kuning_min_hari") in (None, ""):
        import re
        m = re.search(r"keranjang[^.\n]{0,60}(\d+)\s*hari", lower)
        if m:
            campaign["keranjang_kuning_min_hari"] = int(m.group(1))
    if campaign:
        data["campaign"] = campaign

    produk = dict(data.get("produk") or {})
    if not produk.get("posisi") and aturan.get("produk_posisi"):
        produk["posisi"] = aturan["produk_posisi"]
    if produk.get("masuk_maks_detik") in (None, "") and aturan.get("produk_masuk_maks_detik") is not None:
        produk["masuk_maks_detik"] = aturan["produk_masuk_maks_detik"]
    if produk.get("durasi_min_detik") in (None, "") or produk.get("durasi_maks_detik") in (None, ""):
        d_produk = aturan.get("produk_durasi_detik") or {}
        if produk.get("durasi_min_detik") in (None, "") and d_produk.get("min") is not None:
            produk["durasi_min_detik"] = d_produk["min"]
        if produk.get("durasi_maks_detik") in (None, "") and d_produk.get("maks") is not None:
            produk["durasi_maks_detik"] = d_produk["maks"]
    if not produk.get("nama") and aturan.get("produk_nama"):
        produk["nama"] = aturan["produk_nama"][0]
    if "wajib_dibahas" not in produk and aturan.get("produk_wajib_dibahas"):
        produk["wajib_dibahas"] = True
    if produk:
        data["produk"] = produk

    hook = dict(data.get("hook") or {})
    if not hook.get("wajib_persis") and aturan.get("hook_wajib"):
        hook["wajib_persis"] = aturan["hook_wajib"]
    if hook.get("maks_detik") in (None, "") and aturan.get("hook_maks_detik") is not None:
        hook["maks_detik"] = aturan["hook_maks_detik"]
    if hook:
        data["hook"] = hook

    aturan_v2 = dict(data.get("aturan") or {})
    if not aturan_v2.get("momen_wajib") and aturan.get("momen_wajib"):
        aturan_v2["momen_wajib"] = list(aturan["momen_wajib"])

    larangan_manual = aturan_v2.get("larangan") or []
    kode_manual = {
        x.get("kode") if isinstance(x, dict) else x
        for x in larangan_manual
    }
    larangan_baru = list(larangan_manual)
    for larangan in aturan.get("larangan") or []:
        kode = larangan.get("kode")
        if kode not in KODE_LARANGAN_Dikenal:
            continue
        if kode not in kode_manual:
            larangan_baru.append({
                "kode": kode,
                "teks": larangan.get("pesan", ""),
                "aksi": "larangan",
            })
    if larangan_baru:
        aturan_v2["larangan"] = larangan_baru
    if not aturan_v2.get("do") and aturan.get("do"):
        aturan_v2["do"] = list(aturan["do"])
    if not aturan_v2.get("dont") and aturan.get("dont"):
        aturan_v2["dont"] = list(aturan["dont"])
    if aturan_v2:
        data["aturan"] = aturan_v2

    posting = dict(data.get("posting") or {})
    if not posting.get("hashtags") and aturan.get("hashtags"):
        posting["hashtags"] = list(aturan["hashtags"])
    if not posting.get("tags") and aturan.get("tags"):
        posting["tags"] = list(aturan["tags"])
    if posting:
        data["posting"] = posting

    if data.get("versi_skema") is None:
        data["versi_skema"] = 2
    return data


terapkan_brief_ke_skema = isi_skema_v2_dari_brief
