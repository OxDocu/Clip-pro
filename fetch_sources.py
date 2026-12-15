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
import json
import shutil
import subprocess
import sys
import mimetypes
import os
import time
import zipfile
import queue
import threading
from html.parser import HTMLParser
from pathlib import PurePosixPath
from urllib.parse import urlsplit, urlunsplit
import urllib.request
import urllib.error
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


def format_progress(downloaded: int, total: int | None = None,
                    started_at: float = 0.0, now: float | None = None,
                    start_bytes: int = 0) -> str:
    """Format ringkas progress unduhan untuk terminal/UI log."""
    mb = 1024 * 1024
    now = time.monotonic() if now is None else now
    elapsed = max(0.0, now - started_at) if started_at else 0.0
    delta_bytes = max(0, downloaded - start_bytes)
    speed = (delta_bytes / mb) / elapsed if elapsed > 0 else 0.0
    text = f"{downloaded / mb:.1f} MB"
    if total:
        percent = min(100.0, downloaded * 100.0 / total)
        remaining = max(0, total - downloaded)
        eta = (remaining / mb) / speed if speed > 0 else None
        text += f" / {total / mb:.1f} MB ({percent:.1f}%"
        text += f", {speed:.2f} MB/s"
        if eta is not None:
            text += f", ETA {eta:.0f}s"
        text += ")"
    else:
        text += f" ({speed:.2f} MB/s)"
    return text


class _ProgressMonitor:
    def __init__(self, source: str, total: int | None = None,
                 stall_timeout: float = 120.0, interval: float = 5.0,
                 clock=time.monotonic, stream=None, start_bytes: int = 0):
        self.source = source
        self.total = total
        self.stall_timeout = stall_timeout
        self.interval = interval
        self.clock = clock
        self.stream = stream or sys.stdout
        self.start_bytes = start_bytes
        self.started_at = clock()
        self.last_activity = self.started_at
        self.last_print = self.started_at
        self.last_print_bytes = start_bytes
        self.downloaded = start_bytes

    def update(self, downloaded: int, force: bool = False) -> None:
        now = self.clock()
        if downloaded > self.downloaded:
            self.downloaded = downloaded
            self.last_activity = now
        elapsed = now - self.last_print
        bytes_since_print = downloaded - self.last_print_bytes
        if force or elapsed >= self.interval or bytes_since_print >= 10 * 1024 * 1024:
            line = ("  Progress " + self.source + ": " +
                    format_progress(downloaded, self.total, self.started_at,
                                    now, self.start_bytes))
            print(line, file=self.stream, flush=True)
            self.last_print = now
            self.last_print_bytes = downloaded

    def check_stall(self) -> None:
        now = self.clock()
        idle = now - self.last_activity
        if idle >= self.stall_timeout:
            mb = self.downloaded / (1024 * 1024)
            raise RuntimeError(
                f"Unduhan {self.source} stall: tidak ada byte baru selama "
                f"{idle:.0f} detik; sudah turun {mb:.1f} MB.")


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


def _unduh_http(url: str, target: Path, source_label: str | None = None,
                stall_timeout: float = 120.0,
                clock=time.monotonic, stream=None) -> Path:
    """Unduh HTTP ke file .part, resume via Range bila server mendukung."""
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".part")
    label = source_label or url
    mode = "wb"
    start = 0
    if partial.exists() and partial.stat().st_size > 0:
        start = partial.stat().st_size
        print(
            f"  Melanjutkan unduhan {label} dari {start / (1024 * 1024):.1f} MB "
            "(HTTP Range).",
            file=stream or sys.stdout, flush=True,
        )
    headers = {"User-Agent": "Mozilla/5.0"}
    if start:
        headers["Range"] = f"bytes={start}-"
    req = urllib.request.Request(url, headers=headers)

    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            status = getattr(resp, "status", 200)
            content_length = resp.headers.get("Content-Length")
            content_range = resp.headers.get("Content-Range")
            total = None
            if content_range:
                match = re.search(r"/(\d+)$", content_range)
                if match:
                    total = int(match.group(1))
            elif content_length and content_length.isdigit():
                total = start + int(content_length) if status == 206 else int(content_length)

            resumed = start > 0 and status == 206
            if start and not resumed:
                print(
                    f"  Server tidak mendukung resume untuk {label}; "
                    "retry berikutnya akan mengulang dari awal.",
                    file=stream or sys.stdout, flush=True,
                )
                start = 0
                if partial.exists():
                    partial.unlink()

            mode = "ab" if resumed else "wb"
            downloaded = start if resumed else 0
            monitor = _ProgressMonitor(
                label, total=total, stall_timeout=stall_timeout,
                clock=clock, stream=stream, start_bytes=downloaded,
            )
            monitor.update(downloaded)
            try:
                with open(partial, mode) as f:
                    while True:
                        monitor.check_stall()
                        try:
                            chunk = resp.read(1 << 20)
                        except (TimeoutError, urllib.error.URLError) as e:
                            monitor.check_stall()
                            mb = downloaded / (1024 * 1024)
                            raise RuntimeError(
                                f"Unduhan {label} stall: tidak ada byte baru selama "
                                f"{stall_timeout:.0f} detik; sudah turun {mb:.1f} MB."
                            ) from e
                        if not chunk:
                            break
                        f.write(chunk)
                        f.flush()
                        downloaded += len(chunk)
                        monitor.update(downloaded)
                        monitor.check_stall()
            except RuntimeError:
                raise

            fstat = partial.stat().st_size
            os.replace(partial, target)
            print(
                f"  Selesai: {label} - {fstat / (1024 * 1024):.1f} MB.",
                file=stream or sys.stdout, flush=True,
            )
            return target
    except RuntimeError as e:
        if partial.exists():
            mb = partial.stat().st_size / (1024 * 1024)
            raise RuntimeError(
                f"{e} File parsial dipertahankan sebagai {partial.name} "
                f"({mb:.1f} MB); retry akan resume via HTTP Range "
                "bila server mendukung."
            ) from e
        raise
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as e:
        mb = partial.stat().st_size / (1024 * 1024) if partial.exists() else 0.0
        detail = str(e)
        raise RuntimeError(
            f"Gagal mengunduh {label}; sudah turun {mb:.1f} MB. "
            f"File parsial dipertahankan sebagai {partial.name}; "
            f"retry akan resume via HTTP Range bila server mendukung. Detail: {detail}"
        ) from e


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
            if arsip.exists():
                arsip.unlink()
        except RuntimeError as e:
            partial = arsip.with_name(arsip.name + ".part")
            if arsip.exists():
                print(
                    f"  Arsip ZIP Nextcloud dipertahankan: {arsip} "
                    "(ekstraksi dapat diulang)",
                    flush=True,
                )
            elif partial.exists():
                print(
                    f"  File parsial Nextcloud dipertahankan: {partial}",
                    flush=True,
                )
            raise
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


def _unduh_ytdlp(url: str, dir_tujuan: Path, nama: str,
                  stall_timeout: float = 120.0,
                  clock=time.monotonic, stream=None) -> Path:
    dir_tujuan.mkdir(parents=True, exist_ok=True)
    pola_nama = str(dir_tujuan / f"{nama}.%(ext)s")
    cmd = [sys.executable, "-m", "yt_dlp", "--newline", "--continue",
           "-f", "bv*+ba/b",
           "--merge-output-format", "mp4", "-o", pola_nama, url]
    if shutil.which("node"):
        cmd.extend(["--js-runtimes", "node"])
    try:
        proses = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1,
        )
    except OSError as e:
        raise RuntimeError(f"yt-dlp gagal dijalankan untuk {url}: {e}") from e

    output_tail: list[str] = []
    output_queue: queue.Queue = queue.Queue()
    reader_done = threading.Event()
    reader_error: list[BaseException] = []
    assert proses.stdout is not None

    def baca_output() -> None:
        try:
            while True:
                baris = proses.stdout.readline()
                if not baris:
                    break
                output_queue.put(("line", baris))
        except BaseException as exc:
            reader_error.append(exc)
        finally:
            reader_done.set()
            output_queue.put(("done", None))

    pembaca = threading.Thread(target=baca_output, daemon=True)
    pembaca.start()
    output_stream = stream or sys.stdout
    last_activity = clock()

    while True:
        try:
            jenis, baris = output_queue.get(timeout=1.0)
        except queue.Empty:
            jenis, baris = None, None

        if jenis == "line":
            print(baris, end="", file=output_stream, flush=True)
            output_tail.append(baris)
            output_tail[:] = output_tail[-20:]
            last_activity = clock()
        elif jenis == "done":
            pass

        return_code = proses.poll()
        if reader_done.is_set() and return_code is not None:
            break
        if clock() - last_activity >= stall_timeout:
            proses.terminate()
            try:
                proses.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proses.kill()
                proses.wait()
            raise RuntimeError(
                f"yt-dlp stall untuk {url}: tidak ada output selama "
                f"{stall_timeout:g} detik. File parsial yt-dlp "
                "dipertahankan jika ada; retry biasanya melanjutkan "
                "dengan bagian .ytdl."
            )

    if reader_error:
        raise RuntimeError(
            f"yt-dlp gagal membaca output untuk {url}: {reader_error[0]}"
        )
    return_code = proses.wait()
    # Selalu kosongkan item yang mungkin masih menunggu di queue.
    while True:
        try:
            jenis, baris = output_queue.get_nowait()
        except queue.Empty:
            break
        if jenis == "line":
            print(baris, end="", file=output_stream, flush=True)
            output_tail.append(baris)
    tail = "".join(output_tail)[-500:]
    if return_code != 0:
        raise RuntimeError(f"yt-dlp gagal untuk {url}:\n{tail}")
    kandidat = sorted(
        p for p in dir_tujuan.glob(f"{nama}.*")
        if p.is_file()
        and ".part" not in p.name.lower()
        and not p.name.lower().endswith(".ytdl")
    )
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


def _file_sumber_sudah_ada(dir_tujuan: Path, nama: str) -> Path | None:
    """Cari hasil fetch lama tanpa membuka koneksi jaringan."""
    aman = re.sub(r"[^\w\- ]+", "", nama).strip().replace(" ", "-") or "sumber"
    target = Path(dir_tujuan)
    direktori = [target]
    if target.parent:
        bahan = target.parent / "bahan"
        if bahan != target:
            direktori.append(bahan)

    marker = target / f".{aman}.complete"
    if marker.is_file():
        kandidat_marker = sorted(
            p for p in target.glob(f"{aman}__*")
            if p.is_file() and p.stat().st_size > 0
        )
        if kandidat_marker:
            return kandidat_marker[0]
        return marker

    log = target.parent / "sumber.json"
    if log.is_file():
        try:
            catatan = json.loads(log.read_text(encoding="utf-8-sig"))
            if isinstance(catatan, list):
                for item in catatan:
                    if not isinstance(item, dict) or item.get("error"):
                        continue
                    if str(item.get("nama", "")).strip() != str(nama).strip():
                        continue
                    lama = item.get("file")
                    if lama:
                        p = Path(lama)
                        kandidat_lama = [
                            p,
                            target.parent / p,
                            Path.cwd() / p,
                        ]
                        for kandidat in kandidat_lama:
                            if kandidat.is_file() and kandidat.stat().st_size > 0:
                                return kandidat
        except (OSError, json.JSONDecodeError):
            pass

    prefiks = nama.lower().replace("_", "-").replace(" ", "-")
    for direktori_cari in direktori:
        if not direktori_cari.is_dir():
            continue
        for p in direktori_cari.iterdir():
            if not p.is_file() or p.stat().st_size <= 0:
                continue
            if ".part" in p.name.lower() or p.name.lower().endswith(".ytdl"):
                continue
            nama_file = p.name.lower().replace("_", "-").replace(" ", "-")
            prefix_aman = prefiks.lower()
            aman_nama = aman.lower().replace("_", "-").replace(" ", "-")
            if (nama_file.startswith(prefix_aman) or
                    nama_file.startswith(aman_nama)):
                return p
    return None


def unduh_sumber(url: str, dir_tujuan: Path, nama: str,
                 force: bool = False) -> dict:
    """Unduh satu sumber. Kembalikan dict hasil {nama, jenis, file}.
    Sumber yang file-nya sudah ada di dir_tujuan dilewati (fetch aman
    diulang setelah gagal di tengah — tidak mengunduh ulang/duplikat)."""
    jenis, ident = klasifikasi(url)
    aman = re.sub(r"[^\w\- ]+", "", nama).strip().replace(" ", "-") or "sumber"
    if not force:
        sudah_lama = _file_sumber_sudah_ada(dir_tujuan, nama)
        if sudah_lama:
            print(f"  Sudah ada: {sudah_lama.name} — dilewati.")
            return {"nama": nama, "jenis": jenis, "file": str(sudah_lama),
                    "dilewati": True}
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


def unduh_semua(manifest, force: bool = False) -> list[dict]:
    """Unduh semua sumber + aset + brief, sambil mencatat kegagalan per item."""
    manifest.siapkan_folder()
    hasil = []
    if getattr(manifest, "versi_skema", 1) >= 2:
        role_aset = {
            "poster", "logo", "qr", "surat_izin", "brief",
            "b_roll", "testimoni", "produk_akhir", "footage_wajib",
        }
        for bahan in manifest.bahan:
            lokasi = bahan.url or bahan.path
            if not lokasi:
                continue
            target = manifest.dir_aset if bahan.peran in role_aset else manifest.dir_bahan
            label = "aset" if bahan.peran in role_aset else "sumber"
            print(f"Mengunduh {label}: {bahan.nama} ...")
            try:
                hasil.append(unduh_sumber(lokasi, target, bahan.nama, force=force))
            except Exception as e:
                jenis, _ = klasifikasi(lokasi)
                print(f"  Gagal mengunduh {label} {bahan.nama!r}: {e}")
                hasil.append({"nama": bahan.nama, "jenis": jenis, "error": str(e)})
    else:
        for s in manifest.sumber:
            url = s.url or s.path
            print(f"Mengunduh sumber: {s.nama} ...")
            try:
                hasil.append(unduh_sumber(url, manifest.dir_bahan, s.nama, force=force))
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
                hasil.append(unduh_sumber(url, manifest.dir_aset, a["nama"], force=force))
            except Exception as e:
                jenis, _ = klasifikasi(url)
                print(f"  Gagal mengunduh aset {a['nama']!r}: {e}")
                hasil.append({"nama": a["nama"], "jenis": jenis, "error": str(e)})
    if manifest.brief_url:
        lokal = manifest.folder / (manifest.brief_file or "brief.txt")
        if lokal.exists() and lokal.stat().st_size > 0:
            print("Brief lokal sudah ada — unduhan brief dilewati.")
        else:
            print("Mengunduh brief...")
            try:
                hasil.append(unduh_sumber(
                    manifest.brief_url, manifest.folder, "brief"))
            except Exception as e:
                jenis, _ = klasifikasi(manifest.brief_url)
                hasil.append({"nama": "brief", "jenis": jenis, "error": str(e)})
    return hasil
