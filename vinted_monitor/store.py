"""Program memory in SQLite: sent listings, brand topics, DeepL usage, flags."""
from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS sent (listing_id INTEGER PRIMARY KEY, sent_at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS topic (brand_key TEXT PRIMARY KEY, thread_id INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS deepl_usage (month TEXT PRIMARY KEY, chars INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS flag (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS observed (listing_id INTEGER PRIMARY KEY, brand_key TEXT, brand TEXT,
                                     price_eur REAL, seen_at INTEGER);
CREATE INDEX IF NOT EXISTS observed_brand ON observed (brand_key, seen_at);
CREATE TABLE IF NOT EXISTS seen_brand (key TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS fingerprint (fp TEXT PRIMARY KEY, listing_id INTEGER);
"""


class Store:
    def __init__(self, path: Path) -> None:
        self.db = sqlite3.connect(str(path))
        self.db.executescript(SCHEMA)

    def _exec(self, sql: str, *args) -> None:
        with self.db:
            self.db.execute(sql, args)

    def _one(self, sql: str, *args):
        row = self.db.execute(sql, args).fetchone()
        return row[0] if row else None

    def is_sent(self, listing_id: int) -> bool:
        return self._one("SELECT 1 FROM sent WHERE listing_id = ?", listing_id) is not None

    def mark_sent(self, listing_id: int) -> None:
        self._exec("INSERT OR IGNORE INTO sent (listing_id) VALUES (?)", listing_id)

    def count_sent_today(self) -> int:
        return self._one(
            "SELECT COUNT(*) FROM sent WHERE date(sent_at, 'localtime') = date('now', 'localtime')") or 0

    def unmark_sent(self, listing_id: int) -> None:
        self._exec("DELETE FROM sent WHERE listing_id = ?", listing_id)

    def has_fingerprint(self, fp: str) -> bool:
        return self._one("SELECT 1 FROM fingerprint WHERE fp = ?", fp) is not None

    def add_fingerprint(self, fp: str, listing_id: int | None = None) -> None:
        self._exec("INSERT OR IGNORE INTO fingerprint (fp, listing_id) VALUES (?, ?)", fp, listing_id)

    def photo_hashes(self) -> list[str]:
        return [r[0][2:] for r in self.db.execute("SELECT fp FROM fingerprint WHERE fp LIKE 'p:%'")]

    def remove_fingerprints(self, listing_id: int) -> None:
        self._exec("DELETE FROM fingerprint WHERE listing_id = ?", listing_id)

    def add_brand(self, name: str) -> None:
        """Remember a brand seen on Vinted (for the brand autocomplete)."""
        from .brands import norm
        if name and norm(name):
            self._exec("INSERT OR IGNORE INTO seen_brand (key, name) VALUES (?, ?)", norm(name), " ".join(name.split()))

    def observe(self, listing, now: float) -> None:
        """Count a listing once, the first time search shows it (for the «Бренды» statistics)."""
        from .brands import norm
        from .currency import FALLBACK
        if not listing.brand:
            return
        price = listing.price_eur
        if listing.currency not in ("EUR", "GBP", "USD") and listing.currency in FALLBACK:
            price = price / FALLBACK[listing.currency]
        self._exec("INSERT OR IGNORE INTO observed (listing_id, brand_key, brand, price_eur, seen_at) "
                   "VALUES (?, ?, ?, ?, ?)", listing.id, norm(listing.brand), listing.brand, round(price, 2), int(now))

    def observed_rows(self, now: float, days: int = 14) -> list[tuple]:
        return list(self.db.execute(
            "SELECT listing_id, brand_key, brand, price_eur, seen_at FROM observed WHERE seen_at >= ?",
            (int(now - days * 24 * 3600),)))

    def brand_stats(self, now: float) -> dict:
        return compute_brand_stats(self.observed_rows(now), now)

    def brands_seen(self) -> list[str]:
        return [r[0] for r in self.db.execute("SELECT name FROM seen_brand ORDER BY rowid")]

    def topic_id(self, brand_key: str) -> int | None:
        return self._one("SELECT thread_id FROM topic WHERE brand_key = ?", brand_key)

    def set_topic(self, brand_key: str, thread_id: int) -> None:
        self._exec("INSERT OR REPLACE INTO topic (brand_key, thread_id) VALUES (?, ?)", brand_key, thread_id)

    def forget_topic(self, brand_key: str) -> None:
        self._exec("DELETE FROM topic WHERE brand_key = ?", brand_key)

    def deepl_chars(self, month: str) -> int:
        return self._one("SELECT chars FROM deepl_usage WHERE month = ?", month) or 0

    def add_deepl_chars(self, month: str, n: int) -> None:
        self._exec(
            "INSERT INTO deepl_usage (month, chars) VALUES (?, ?) "
            "ON CONFLICT(month) DO UPDATE SET chars = chars + excluded.chars", month, n,
        )

    def flag(self, name: str) -> bool:
        return self._one("SELECT 1 FROM flag WHERE name = ?", name) is not None

    def set_flag(self, name: str) -> None:
        self._exec("INSERT OR IGNORE INTO flag (name) VALUES (?)", name)


def compute_brand_stats(rows, now: float) -> dict:
    """rows of (listing_id, brand_key, brand, price_eur, seen_at); one listing counts once.
    Returns brand key → {name, day, week, prev_week, median_eur}."""
    day, week = 24 * 3600, 7 * 24 * 3600
    out: dict = {}
    prices: dict = {}
    counted: set = set()
    for listing_id, key, brand, price, seen in rows:
        if listing_id in counted:
            continue
        counted.add(listing_id)
        st = out.setdefault(key, {"name": brand, "day": 0, "week": 0, "prev_week": 0, "median_eur": None})
        age = now - seen
        if age <= week:
            st["week"] += 1
            prices.setdefault(key, []).append(price)
            if age <= day:
                st["day"] += 1
        elif age <= 2 * week:
            st["prev_week"] += 1
    for key, values in prices.items():
        values.sort()
        mid = len(values) // 2
        out[key]["median_eur"] = values[mid] if len(values) % 2 else round((values[mid - 1] + values[mid]) / 2, 2)
    return out
