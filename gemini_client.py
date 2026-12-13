"""Klien Gemini untuk clip-pro — pengaturan gampang diubah operator.

Pengaturan dibaca dari blok `gemini:` di config.yaml (sejajar blok
clip:/whisper:/output:):

    gemini:
      enabled: true                  # matikan bila tidak mau pakai sama sekali
      api_key: ""                    # isi di sini, ATAU pakai env di bawah
      model: gemini-flash-latest     # ganti model cukup ubah baris ini

Environment menimpa config (berguna agar kunci tidak tertulis di file):
    GEMINI_API_KEY   -> menimpa api_key
    GEMINI_MODEL     -> menimpa model

Tanpa api_key dari dua sumber itu, semua fitur Gemini dilewati diam-diam
dan app tetap jalan offline penuh.
"""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path

MODEL_DEFAULT = "gemini-flash-latest"


def muat_pengaturan(path_config: Path | None = None) -> dict:
    """Gabungkan config.yaml + environment jadi pengaturan efektif."""
    if path_config is None:
        path_config = Path(__file__).parent / "config.yaml"
    blok: dict = {}
    if Path(path_config).exists():
        import yaml
        data = yaml.safe_load(Path(path_config).read_text(encoding="utf-8")) or {}
        blok = data.get("gemini") or {}

    api_key = os.environ.get("GEMINI_API_KEY") or blok.get("api_key") or ""
    model = os.environ.get("GEMINI_MODEL") or blok.get("model") or MODEL_DEFAULT
    return {
        "enabled": bool(blok.get("enabled", True)),
        "api_key": str(api_key).strip(),
        "model": str(model).strip() or MODEL_DEFAULT,
    }


def panggil_json(prompt: str, pengaturan: dict | None = None) -> dict:
    """Kirim prompt ke Gemini, kembalikan jawaban sebagai dict JSON.

    Melempar RuntimeError bila tidak ada api_key / panggilan gagal —
    pemanggil yang memutuskan apakah kegagalan itu fatal.
    """
    cfg = pengaturan or muat_pengaturan()
    if not cfg["api_key"]:
        raise RuntimeError("GEMINI_API_KEY belum diatur")
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json"},
    }).encode()
    url = ("https://generativelanguage.googleapis.com/v1beta/models/"
           f"{cfg['model']}:generateContent?key={cfg['api_key']}")
    req = urllib.request.Request(url, data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read())
    teks_json = data["candidates"][0]["content"]["parts"][0]["text"]
    return json.loads(teks_json)
