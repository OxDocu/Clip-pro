"""Pengunduh multi-sumber untuk mode project.

Tiap campaign Clippo sumbernya beda-beda. Modul ini menerima semua
jenis sumber yang terlihat di campaign nyata dan menurunkannya jadi
file lokal di folder project:

    youtube   -> yt-dlp
    tiktok    -> yt-dlp
    drive     -> file Google Drive (gdown bila ada, fallback unduh langsung)
    sheet     -> Google Sheet diekspor jadi teks (untuk brief)
    doc       -> Google Docs diekspor jadi teks (untuk brief)
    file      -> link file langsung (http/https)
    lokal     -> file yang sudah ada di disk
"""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
import mimetypes
import zipfile
from html.parser import HTMLParser
from pathlib import PurePosixPath
from urllib.parse import urlsplit, urlunsplit
import urllib.request
from pathlib import Path

POLA = [
    ("youtube", re.compile(r"(youtube\.com/(watch|shorts|live)|youtu\.be/)")),
    ("tiktok", re.compile(r"tiktok\.com/")),
    ("sheet", re.compile(r"docs\.google\.com/spreadsheets/d/([\w-]+)")),
    ("doc", re.compile(r"docs\.google\.com/document/d/([\w-]+)")),
    ("drive_folder", re.compile(r"drive\.google\.com/drive/folders/([\w-]+)")),
    ("drive", re.compile(r"drive\.google\.com/file/d/([\w-]+)")),
    ("drive", re.compile(r"drive\.google\.com/open\?id=([\w-]+)")),
    ("nextcloud", re.compile(r"/index\.php/s/([\w]+)")),
]


def klasifikasi(url: str) -> tuple[str, str]:
    """Kembalikan (jenis, id_atau_url). Jenis: youtube/tiktok/sheet/doc/
    drive/drive_folder/file/lokal."""
    if not url:
        return ("kosong", "")
    if not url.startswith(("http://", "https://")):
        return ("lokal", url)
    for jenis, pola in POLA:
        m = pola.search(url)
        if m:
            return (jenis, m.group(1) if m.groups() else url)
    return ("file", url)


def _unduh_http(url: str, target: Path) -> Path:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    target.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(req, timeout=60) as resp, open(target, "wb") as f:
        while True:
            chunk = resp.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
    return target


class _NextcloudShareParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.fields: dict[str, str] = {}

    def handle_starttag(self, tag, attrs):
        if tag.lower() != "input":
            return
        fields = dict(attrs)
        name = fields.get("name")
        if name in ("filename", "mimetype", "filesize"):
            self.fields[name] = fields.get("value", "")


def _nextcloud_share_urls(url: str) -> tuple[str, str]:
    parsed = urlsplit(url)
    path = parsed.path.rstrip("/")
    if path.endswith("/download"):
        path = path[:-len("/download")]
    share = urlunsplit((parsed.scheme, parsed.netloc, path,
                        parsed.query, ""))
    download = urlunsplit((parsed.scheme, parsed.netloc, path + "/download",
                           parsed.query, ""))
    return share, download


def _nextcloud_metadata(url: str) -> dict[str, str]:
    share_url, _ = _nextcloud_share_urls(url)
    req = urllib.request.Request(
        share_url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as response:
        page = response.read(4 * 1024 * 1024).decode(
            response.headers.get_content_charset() or "utf-8", "replace")
    parser = _NextcloudShareParser()
    parser.feed(page)
    if not parser.fields.get("mimetype"):
        raise RuntimeError(
            "Tidak bisa membaca metadata share Nextcloud; "
            "pastikan link dapat diakses tanpa login.")
    return parser.fields


def _safe_archive_parts(name: str) -> list[str]:
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    if (path.is_absolute() or
            any(part == ".." for part in path.parts) or
            (path.parts and re.match(r"^[A-Za-z]:", path.parts[0]))):
        raise RuntimeError(f"Path tidak aman di ZIP Nextcloud: {name!r}")
    parts = []
    for part in path.parts:
        if part in ("", "."):
            continue
        safe = re.sub(r"[^\w.-]+", "-", part).strip("-.")
        parts.append(safe or "file")
    return parts


def _ekstrak_folder_nextcloud(arsip: Path, dir_tujuan: Path,
                              nama: str) -> list[Path]:
    hasil = []
    nama_dipakai = set()
    try:
        with zipfile.ZipFile(arsip) as zf:
            for entry in zf.infolist():
                if entry.is_dir():
                    continue
                bagian = _safe_archive_parts(entry.filename)
                if not bagian:
                    continue
                nama_file = f"{nama}__{'__'.join(bagian)}"
                dasar = Path(nama_file)
                target = dir_tujuan / dasar
                nomor = 2
                while nama_file.lower() in nama_dipakai:
                    target = dasar.with_name(
                        f"{dasar.stem}-{nomor}{dasar.suffix}")
                    nama_file = target.name
                    nomor += 1
                nama_dipakai.add(nama_file.lower())
                with zf.open(entry) as sumber, target.open("wb") as tujuan:
                    shutil.copyfileobj(sumber, tujuan)
                hasil.append(target)
    except zipfile.BadZipFile as e:
        raise RuntimeError(
            "Unduhan folder Nextcloud bukan arsip ZIP yang valid.") from e
    return hasil


def _unduh_nextcloud(url: str, dir_tujuan: Path, nama: str) -> Path:
    """Unduh file Nextcloud atau ekstrak seluruh folder share, termasuk subfolder."""
    dir_tujuan.mkdir(parents=True, exist_ok=True)
    metadata = _nextcloud_metadata(url)
    _, url_download = _nextcloud_share_urls(url)
    if metadata["mimetype"] == "httpd/unix-directory":
        penanda = dir_tujuan / f".{nama}.complete"
        sudah = sorted(dir_tujuan.glob(f"{nama}__*"))
        if penanda.is_file() and sudah:
            print(f"  Folder Nextcloud sudah lengkap: {len(sudah)} file.")
            return sudah[0]
        ukuran = metadata.get("filesize", "")
        if ukuran.isdigit():
            print(f"  Folder Nextcloud berukuran "
                  f"{int(ukuran) / (1024 * 1024):.1f} MB.")
        arsip = dir_tujuan / f".{nama}.download.zip"
        try:
            _unduh_http(url_download, arsip)
            hasil = _ekstrak_folder_nextcloud(arsip, dir_tujuan, nama)
            if not hasil:
                raise RuntimeError(
                    "Folder Nextcloud berhasil diunduh, tetapi tidak "
                    "berisi file yang bisa diekstrak.")
            penanda.write_text("complete\n", encoding="utf-8")
        finally:
            if arsip.exists():
                arsip.unlink()
        print(f"  {len(hasil)} file dari folder Nextcloud dipindah ke "
              f"{dir_tujuan}")
        return hasil[0]

    filename = metadata.get("filename", "")
    suffix = Path(filename).suffix or \
        mimetypes.guess_extension(metadata["mimetype"]) or ".bin"
    target = dir_tujuan / f"{nama}{suffix}"
    if target.is_file() and target.stat().st_size:
        print(f"  File Nextcloud sudah ada: {target.name} — dilewati.")
        return target
    return _unduh_http(url_download, target)


def _unduh_ytdlp(url: str, dir_tujuan: Path, nama: str) -> Path:
    dir_tujuan.mkdir(parents=True, exist_ok=True)
    pola_nama = str(dir_tujuan / f"{nama}.%(ext)s")
    cmd = [sys.executable, "-m", "yt_dlp", "-f", "bv*+ba/b",
           "--merge-output-format", "mp4", "-o", pola_nama, url]
    if shutil.which("node"):
        cmd.extend(["--js-runtimes", "node"])
    hasil = subprocess.run(cmd, capture_output=True, text=True)
    if hasil.returncode != 0:
        raise RuntimeError(f"yt-dlp gagal untuk {url}:\n{hasil.stderr[-500:]}")
    kandidat = sorted(dir_tujuan.glob(f"{nama}.*"))
    if not kandidat:
        raise RuntimeError(f"yt-dlp selesai tapi file tidak ditemukan: {nama}")
    return kandidat[0]


def _unduh_drive(file_id: str, dir_tujuan: Path, nama: str) -> Path:
    dir_tujuan.mkdir(parents=True, exist_ok=True)
    try:
        import gdown  # type: ignore

        keluar = gdown.download(id=file_id, output=str(dir_tujuan) + "/",
                                quiet=False)
        if keluar:
            return Path(keluar)
    except Exception as e:  # gdown tidak ada/gagal -> coba jalur langsung
        print(f"  (gdown tidak dipakai: {e})")
    # Fallback: unduh langsung (file publik berukuran kecil-menengah)
    target = dir_tujuan / nama
    url = f"https://drive.google.com/uc?export=download&id={file_id}"
    return _unduh_http(url, target)


def _unduh_drive_folder(folder_id: str, dir_tujuan: Path, nama: str) -> Path:
    """Unduh isi folder Google Drive via gdown, lalu ratakan semua file
    di dalamnya ke dir_tujuan (pemilih segmen hanya memindai satu
    tingkat folder bahan). Kembalikan file pertama yang terunduh."""
    try:
        import gdown  # type: ignore
    except ImportError:
        raise RuntimeError("gdown belum terpasang; folder Drive tidak "
                           "bisa diunduh.")
    dir_tujuan.mkdir(parents=True, exist_ok=True)
    sementara = dir_tujuan / f".unduh-{nama}"
    if sementara.exists():
        shutil.rmtree(sementara)
    sementara.mkdir(parents=True)
    try:
        gdown.download_folder(id=folder_id, output=str(sementara),
                              quiet=False, use_cookies=False)
    except Exception as e:  # sebagian file mungkin sudah turun; lanjut
        print(f"  (peringatan gdown: {e})")
    terunduh = sorted(p for p in sementara.rglob("*") if p.is_file())
    if not terunduh:
        shutil.rmtree(sementara, ignore_errors=True)
        raise RuntimeError(
            "Folder Drive tidak bisa diunduh (tidak ada file yang "
            "turun). Pastikan link foldernya bisa diakses publik.")
    pertama = None
    for p in terunduh:
        target = dir_tujuan / f"{nama}__{p.name}"
        if target.exists():
            target = dir_tujuan / f"{nama}__{p.parent.name}-{p.name}"
        shutil.move(str(p), str(target))
        if pertama is None:
            pertama = target
    shutil.rmtree(sementara, ignore_errors=True)
    print(f"  {len(terunduh)} file dari folder Drive dipindah ke "
          f"{dir_tujuan}")
    return pertama


def _ekspor_teks_google(jenis: str, doc_id: str, target: Path) -> Path:
    if jenis == "sheet":
        url = (f"https://docs.google.com/spreadsheets/d/{doc_id}"
               "/export?format=csv")
    else:
        url = f"https://docs.google.com/document/d/{doc_id}/export?format=txt"
    return _unduh_http(url, target)


def unduh_sumber(url: str, dir_tujuan: Path, nama: str) -> dict:
    """Unduh satu sumber. Kembalikan dict hasil {nama, jenis, file}.
    Sumber yang file-nya sudah ada di dir_tujuan dilewati (fetch aman
    diulang setelah gagal di tengah — tidak mengunduh ulang/duplikat)."""
    jenis, ident = klasifikasi(url)
    aman = re.sub(r"[^\w\- ]+", "", nama).strip().replace(" ", "-") or "sumber"
    if jenis not in ("lokal", "kosong", "nextcloud") and Path(dir_tujuan).exists():
        sudah = sorted(p for p in Path(dir_tujuan).glob(f"{aman}*")
                       if p.is_file()
                       and ".part" not in p.name.lower()
                       and not p.name.lower().endswith(".ytdl"))
        if sudah:
            print(f"  Sudah ada: {sudah[0].name} — dilewati.")
            return {"nama": nama, "jenis": jenis, "file": str(sudah[0])}
    if jenis == "lokal":
        asal = Path(ident).expanduser()
        if not asal.is_file():
            raise FileNotFoundError(f"File lokal tidak ada: {ident}")
        tujuan_dir = Path(dir_tujuan)
        tujuan_dir.mkdir(parents=True, exist_ok=True)
        tujuan = tujuan_dir / f"{aman}{asal.suffix}"
        if asal.resolve() != tujuan.resolve():
            shutil.copy2(asal, tujuan)
        else:
            tujuan = asal
        return {"nama": nama, "jenis": jenis, "file": str(tujuan)}
    if jenis in ("youtube", "tiktok"):
        berkas = _unduh_ytdlp(url, dir_tujuan, aman)
    elif jenis == "drive":
        berkas = _unduh_drive(ident, dir_tujuan, aman)
    elif jenis == "drive_folder":
        berkas = _unduh_drive_folder(ident, dir_tujuan, aman)
    elif jenis in ("sheet", "doc"):
        berkas = _ekspor_teks_google(jenis, ident, dir_tujuan / f"{aman}.txt")
    elif jenis == "nextcloud":
        berkas = _unduh_nextcloud(url, dir_tujuan, aman)
    elif jenis == "file":
        ekst = Path(url.split("?")[0]).suffix or ".bin"
        berkas = _unduh_http(url, dir_tujuan / f"{aman}{ekst}")
    else:
        raise ValueError(f"Sumber kosong/tidak dikenal: {url!r}")
    return {"nama": nama, "jenis": jenis, "file": str(berkas)}


def unduh_semua(manifest) -> list[dict]:
    """Unduh semua sumber + aset + brief, sambil mencatat kegagalan per item."""
    manifest.siapkan_folder()
    hasil = []
    for s in manifest.sumber:
        url = s.url or s.path
        print(f"Mengunduh sumber: {s.nama} ...")
        try:
            hasil.append(unduh_sumber(url, manifest.dir_bahan, s.nama))
        except Exception as e:
            jenis, _ = klasifikasi(url)
            print(f"  Gagal mengunduh sumber {s.nama!r}: {e}")
            hasil.append({"nama": s.nama, "jenis": jenis, "error": str(e)})
    for a in manifest.aset:
        url = a.get("url") or a.get("path", "")
        if not url:
            continue
        print(f"Mengunduh aset: {a['nama']} ...")
        try:
            hasil.append(unduh_sumber(url, manifest.dir_aset, a["nama"]))
        except Exception as e:
            jenis, _ = klasifikasi(url)
            print(f"  Gagal mengunduh aset {a['nama']!r}: {e}")
            hasil.append({"nama": a["nama"], "jenis": jenis, "error": str(e)})
    if manifest.brief_url:
        lokal = manifest.folder / (manifest.brief_file or "brief.txt")
        if lokal.exists() and lokal.stat().st_size > 0:
            print("Brief lokal sudah ada — unduhan brief dilewati.")
        else:
            print("Mengunduh brief ...")
            try:
                hasil.append(unduh_sumber(manifest.brief_url, manifest.folder,
                                           "brief"))
            except Exception as e:
                jenis, _ = klasifikasi(manifest.brief_url)
                print(f"  Gagal mengunduh brief: {e}")
                hasil.append({"nama": "brief", "jenis": jenis, "error": str(e)})
    return hasil
