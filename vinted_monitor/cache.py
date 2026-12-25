"""«Очистить кеш»: downloaded photos, card folders, the log and temporary files.

Never touched: settings, prompts and the databases (they remember what was already posted —
deleting them would bring duplicates back — plus brand topics and statistics).
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

JUNK_SUFFIXES = (".tmp", ".part", ".old", ".bak")
# Never removed, whatever their name looks like: brand statistics, settings, prompts, memory of posted cards.
PROTECTED = ("stats", "settings", "state", "prompt", "recent")
LOG = "monitor.log"


def _tree_size(path: Path) -> int:
    total = 0
    for root, _, files in os.walk(path):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
            except OSError:
                pass
    return total


def _junk(data_dir: Path) -> list[Path]:
    if not data_dir.exists():
        return []
    return [p for p in data_dir.iterdir() if p.is_file() and p.suffix.lower() in JUNK_SUFFIXES
            and not p.name.lower().startswith(PROTECTED)]


def cache_size(photos_dir: Path, data_dir: Path) -> int:
    photos_dir, data_dir = Path(photos_dir), Path(data_dir)
    size = _tree_size(photos_dir) if photos_dir.exists() else 0
    log = data_dir / LOG
    if log.exists():
        size += log.stat().st_size
    return size + sum(p.stat().st_size for p in _junk(data_dir))


def clear_cache(photos_dir: Path, data_dir: Path) -> int:
    """Returns how many bytes were freed. Files in use are skipped."""
    photos_dir, data_dir = Path(photos_dir), Path(data_dir)
    before = cache_size(photos_dir, data_dir)
    if photos_dir.exists():
        for item in photos_dir.iterdir():
            if item.is_symlink():
                continue
            if item.is_dir():
                shutil.rmtree(item, ignore_errors=True)
            else:
                try:
                    item.unlink()
                except OSError:
                    pass
    log = data_dir / LOG
    if log.exists():
        try:
            with open(log, "w", encoding="utf-8"):
                pass
        except OSError:
            pass
    for p in _junk(data_dir):
        try:
            p.unlink()
        except OSError:
            pass
    return max(0, before - cache_size(photos_dir, data_dir))


def human_size(n: int) -> str:
    if n < 1024 * 1024:
        return f"{n // 1024} КБ"
    if n < 1024 ** 3:
        return f"{n / 1024 / 1024:.1f} МБ"
    return f"{n / 1024 ** 3:.2f} ГБ"
