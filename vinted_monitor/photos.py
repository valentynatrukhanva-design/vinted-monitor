"""Download every listing photo separately and store it as JPEG."""
from __future__ import annotations

import io
import time
from pathlib import Path

from PIL import Image

from .http import get_with_retry


def to_jpeg(data: bytes, dest: Path) -> None:
    with Image.open(io.BytesIO(data)) as im:
        if im.mode in ("RGBA", "LA", "P"):
            im = im.convert("RGBA")
            bg = Image.new("RGB", im.size, (255, 255, 255))
            bg.paste(im, mask=im.getchannel("A"))
            im = bg
        elif im.mode != "RGB":
            im = im.convert("RGB")
        im.save(dest, "JPEG", quality=95, optimize=True)


def save_photos(urls: list[str], dest: Path, session, sleep=time.sleep) -> list[Path]:
    dest.mkdir(parents=True, exist_ok=True)
    saved: list[Path] = []
    for url in urls:
        if sleep(0):  # «Стоп» pressed (the interruptible sleep returns True)
            break
        try:
            r = get_with_retry(session, url, tries=3, sleep=sleep)
            if r.status_code != 200:
                continue
            path = dest / f"{len(saved) + 1}.jpg"
            to_jpeg(r.content, path)
            saved.append(path)
        except Exception:
            continue
    return saved


def image_hash(path: Path) -> str | None:
    """Difference hash (16×16): equal for the same photo even after re-compression."""
    try:
        with Image.open(path) as im:
            g = im.convert("L").resize((17, 16), Image.Resampling.LANCZOS)
    except Exception:
        return None
    px = g.tobytes()
    bits = 0
    for row in range(16):
        for col in range(16):
            left, right = px[row * 17 + col], px[row * 17 + col + 1]
            bits = (bits << 1) | (left > right)
    return f"{bits:064x}"


MAX_DISTANCE = 12  # of 256 bits: same photo re-saved or re-compressed


def similar(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    return bin(int(a, 16) ^ int(b, 16)).count("1") <= MAX_DISTANCE
