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

from dataclasses import dataclass, field
from pathlib import Path

import yaml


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


@dataclass
class Manifest:
    nama: str
    folder: Path
    platform: list = field(default_factory=lambda: ["tiktok"])
    bahasa: str = "id"
    sumber: list = field(default_factory=list)      # list[Sumber]
    brief_file: str = ""
    brief_url: str = ""
    hashtags: list = field(default_factory=list)
    tags: list = field(default_factory=list)
    produk: Produk = field(default_factory=Produk)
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
    if not data.get("nama"):
        raise ValueError("project.yaml wajib punya field 'nama'")

    sumber = [Sumber(**s) for s in data.get("sumber", [])]
    brief = data.get("brief") or {}
    posting = data.get("posting") or {}
    produk = Produk(**(posting.get("produk") or {}))

    return Manifest(
        nama=data["nama"],
        folder=path_yaml.parent,
        platform=data.get("platform") or ["tiktok"],
        bahasa=data.get("bahasa", "id"),
        sumber=sumber,
        brief_file=brief.get("file", ""),
        brief_url=brief.get("url", ""),
        hashtags=posting.get("hashtags") or [],
        tags=posting.get("tags") or [],
        produk=produk,
        aset=data.get("aset") or [],
        render_caption=bool((data.get("render") or {}).get("caption", True)),
    )


TEMPLATE = """\
nama: "{nama}"
platform: [tiktok]
bahasa: id

# Sumber dan Bahan Video — semua jenis link didukung:
# YouTube, TikTok, Google Drive (file/folder), Google Sheet (brief),
# atau link file langsung.
sumber:
  - nama: "Video utama"
    url: ""
    wajib: true
    gabung: true

brief:
  file: brief.txt
  url: ""

posting:
  hashtags: []
  tags: []
  produk:
    nama: ""
    link: ""
    wajib_disebut: false

# Caption opsional: matikan bila bahan video sudah ada caption bakarnya.
# Bisa dioverride sekali jalan: project.py build <folder> --tanpa-caption
render:
  caption: true

aset: []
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
