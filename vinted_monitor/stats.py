"""Brand statistics that keep themselves up to date — no «Старт» needed, nothing is posted.

Vinted's search no longer shows when an item was listed, but item ids grow over time across
all Vinted sites. The collector regularly reads the newest listings of all brands and remembers
"id N was the newest at time T" (the clock). With two or more such points the age of any
listing can be estimated from its id, so a single search page per brand tells how many of its
listings appeared in the last day and week.
"""
from __future__ import annotations

import json
import logging
import random
import sqlite3
import threading
import time
from pathlib import Path
from typing import Callable

from . import pause
from .brands import norm
from .currency import FALLBACK
from .listing import Listing

log = logging.getLogger("vinted_monitor")

DAY = 24 * 3600
WEEK = 7 * DAY
FULL_PAGE = 90           # a shorter search page holds every listing there is
ROUND_EVERY = DAY        # one round a day...
PER_DAY = 25             # ...over this many brands, the longest unchecked first: all ~200 take about a week
RETRY_AFTER = 3 * 3600   # nothing answered at all (no internet): try again after this
RESUME = DAY // 2        # a round cut short by a restart goes on: numbers younger than this are not asked again
FRESH = 21 * DAY         # older numbers are not shown (a cycle takes ~8 days, more if the computer is off)
SAME_CHECK = 3 * DAY     # sites of one brand further apart than this do not belong to one check
FEED_DAYS = 3 * DAY
MIN_SPAN = 1800          # a page covering less time than this is too noisy to extrapolate
HISTORY_DAYS = 7

SCHEMA = """
CREATE TABLE IF NOT EXISTS clock (id INTEGER NOT NULL, ts INTEGER NOT NULL, domain TEXT);
CREATE INDEX IF NOT EXISTS clock_ts ON clock (ts);
CREATE TABLE IF NOT EXISTS snapshot (brand_key TEXT, name TEXT, domain TEXT, ts INTEGER,
                                     day INTEGER, week INTEGER, full INTEGER, prices TEXT,
                                     exact INTEGER, span INTEGER,
                                     PRIMARY KEY (brand_key, domain));
CREATE TABLE IF NOT EXISTS history (brand_key TEXT, domain TEXT, date TEXT, day INTEGER,
                                    PRIMARY KEY (brand_key, domain, date));
CREATE TABLE IF NOT EXISTS feed (listing_id INTEGER PRIMARY KEY, brand_key TEXT, name TEXT, seen_at INTEGER);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS asked (brand_key TEXT PRIMARY KEY, ts INTEGER);
"""
# columns added after the first version: old databases get them, nothing is removed
ADDED = {"clock": ("domain TEXT",), "snapshot": ("exact INTEGER", "span INTEGER")}


def _eur(l: Listing) -> float:
    if l.currency not in ("EUR", "GBP", "USD") and l.currency in FALLBACK:
        return round(l.price_eur / FALLBACK[l.currency], 2)
    return l.price_eur


def _date(ts: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(ts))


class StatsStore:
    """stats.db — separate from the posting databases, safe to use from two threads."""

    def __init__(self, path: Path) -> None:
        self.lock = threading.Lock()
        self.db = sqlite3.connect(str(path), check_same_thread=False, timeout=10)
        with self.lock:
            self._migrate()

    def _migrate(self) -> None:
        tables = {r[0] for r in self.db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        with self.db:
            for table, columns in ADDED.items():
                if table not in tables:
                    continue
                have = {r[1] for r in self.db.execute(f"PRAGMA table_info({table})")}
                for col in columns:
                    if col.split()[0] not in have:
                        self.db.execute(f"ALTER TABLE {table} ADD COLUMN {col}")
        self.db.executescript(SCHEMA)
        # snapshots from the first version were counted wrongly: recount soon (nothing is deleted)
        if not self.db.execute("SELECT 1 FROM meta WHERE key = 'format'").fetchone() \
                and self.db.execute("SELECT 1 FROM snapshot WHERE span IS NULL LIMIT 1").fetchone():
            with self.db:
                self.db.execute("DELETE FROM meta WHERE key = 'last_round'")
                self.db.execute("INSERT OR REPLACE INTO meta VALUES ('format', '2')")

    def _exec(self, sql: str, *args) -> None:
        with self.lock, self.db:
            self.db.execute(sql, args)

    def _all(self, sql: str, *args) -> list:
        with self.lock:
            return list(self.db.execute(sql, args))

    # ---- clock: newest listing id on a site at a moment ----
    def add_clock_point(self, listing_id: int, ts: float, domain: str | None = None) -> None:
        self._exec("INSERT INTO clock (id, ts, domain) VALUES (?, ?, ?)", int(listing_id), int(ts), domain)
        self._exec("DELETE FROM clock WHERE ts < ?", int(ts - 30 * DAY))

    def _points(self, domain: str | None) -> list[tuple[int, int]]:
        rows = self._all("SELECT id, ts FROM clock WHERE domain = ?", domain) if domain else []
        if len({r[0] for r in rows}) < 2:          # too few on this site yet: use all sites
            rows = self._all("SELECT id, ts FROM clock")
        chain: list[tuple[int, int]] = []
        for listing_id, ts in sorted(rows, key=lambda r: (r[1], r[0])):
            if chain and ts == chain[-1][1]:
                if listing_id > chain[-1][0]:
                    chain[-1] = (listing_id, ts)
                continue
            if not chain or listing_id > chain[-1][0]:   # later moments must have bigger ids
                chain.append((listing_id, ts))
        return chain

    def estimate_ts(self, listing_id: int, domain: str | None = None, now: float | None = None) -> float | None:
        points = self._points(domain)
        if len(points) < 2:
            return None
        if listing_id >= points[-1][0]:                         # newer than the last point
            recent = [p for p in points if p[1] >= points[-1][1] - 2 * DAY]
            ref = recent[0] if len(recent) >= 2 else points[-2]
            rate = (points[-1][0] - ref[0]) / max(1, points[-1][1] - ref[1])
            ts = points[-1][1] + (listing_id - points[-1][0]) / rate if rate > 0 else points[-1][1]
            return min(ts, now) if now is not None else ts
        for (id_a, ts_a), (id_b, ts_b) in zip(points, points[1:]):
            if id_a <= listing_id <= id_b:
                return ts_a + (listing_id - id_a) * (ts_b - ts_a) / max(1, id_b - id_a)
        (id_a, ts_a), (id_b, ts_b) = points[0], points[-1]          # older than the first point
        rate = (id_b - id_a) / max(1, ts_b - ts_a)                  # ids per second
        return ts_a - (id_a - listing_id) / rate if rate > 0 else None

    # ---- snapshots of one brand on one site ----
    def save_snapshot(self, brand: str, domain: str, listings: list[Listing], now: float,
                      page: list[Listing] | None = None) -> dict | None:
        """listings: this brand's listings from one newest-first search page;
        page: the whole page (its oldest listing tells how much time the page covers)."""
        page = listings if page is None else page
        if not page:
            day, week, exact, span, prices = 0, 0, True, 0, []
        else:
            oldest = self.estimate_ts(min(l.id for l in page), domain, now)
            if oldest is None:
                return None
            span = max(0.0, now - oldest)
            complete = len(page) < FULL_PAGE          # Vinted had nothing more to show
            ages, prices = [], []
            for l in listings:
                ts = self.estimate_ts(l.id, domain, now)
                if ts is None:
                    continue
                age = max(0.0, now - ts)
                ages.append(age)
                if age <= WEEK:
                    prices.append(_eur(l))
            exact = complete or span >= DAY
            if exact:
                day = sum(1 for a in ages if a <= DAY)
            else:                                     # the page covers only a few hours: scale to 24 h
                day = round(len(ages) * DAY / max(span, MIN_SPAN))
            week = sum(1 for a in ages if a <= WEEK) if complete or span >= WEEK else None
        self._exec("INSERT OR REPLACE INTO snapshot (brand_key, name, domain, ts, day, week, full, prices, exact, span)"
                   " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                   norm(brand), brand, domain, int(now), day, week, int(not exact), ",".join(f"{p:.2f}" for p in prices),
                   int(exact), int(span))
        self._exec("INSERT OR REPLACE INTO history VALUES (?, ?, ?, ?)", norm(brand), domain, _date(now), day)
        self._exec("DELETE FROM history WHERE date < ?", _date(now - 60 * DAY))
        return {"day": day, "week": week, "exact": exact}

    # ---- the all-brands feed: discovers brands nobody added ----
    def observe_feed(self, listings: list[Listing], now: float) -> None:
        for l in listings:
            if l.brand:
                self._exec("INSERT OR IGNORE INTO feed VALUES (?, ?, ?, ?)", l.id, norm(l.brand), l.brand, int(now))
        self._exec("DELETE FROM feed WHERE seen_at < ?", int(now - 14 * DAY))

    def checked_since(self, brand: str, domain: str, ts: float) -> bool:
        return bool(self._all("SELECT 1 FROM snapshot WHERE brand_key = ? AND domain = ? AND ts > ? "
                              "AND span IS NOT NULL", norm(brand), domain, int(ts)))

    # ---- whose turn it is ----
    def mark_asked(self, brand: str, ts: float) -> None:
        self._exec("INSERT OR REPLACE INTO asked VALUES (?, ?)", norm(brand), int(ts))

    def asked(self) -> dict[str, int]:
        """brand key -> when it was last checked (also by versions that kept only the numbers)."""
        out = dict(self._all("SELECT brand_key, MAX(ts) FROM snapshot GROUP BY brand_key"))
        for key, ts in self._all("SELECT brand_key, ts FROM asked"):
            out[key] = max(ts, out.get(key, 0))
        return out

    def batch(self, since: float) -> list[str]:
        """Brand keys of a round that was cut short after `since`."""
        rows = self._all("SELECT value FROM meta WHERE key = 'batch'")
        data = json.loads(rows[0][0]) if rows else {}
        return data["brands"] if data and data["began"] > since else []

    def set_batch(self, keys: list[str], began: float) -> None:
        self._exec("INSERT OR REPLACE INTO meta VALUES ('batch', ?)", json.dumps({"began": began, "brands": keys}))

    def set_last_round(self, ts: float) -> None:
        self._exec("INSERT OR REPLACE INTO meta VALUES ('last_round', ?)", str(int(ts)))

    def last_round(self) -> float | None:
        rows = self._all("SELECT value FROM meta WHERE key = 'last_round'")
        return float(rows[0][0]) if rows else None

    def stats(self, now: float) -> dict:
        """brand key → {name, day, exact, week, days, trend, median_eur, feed_day, checked_at, stale}.
        day: new listings in 24 h on the checked sites; week: in 7 days (None while unknown);
        days: how many days were observed; trend: today ÷ an ordinary day (None while unknown)."""
        out: dict = {}

        def entry(key, name):
            return out.setdefault(key, {"name": name, "day": None, "exact": True, "week": None, "days": 0,
                                        "trend": None, "median_eur": None, "feed_day": 0, "checked_at": 0,
                                        "stale": False, "prices": [], "_week": [], "_domains": set()})

        rows = self._all("SELECT brand_key, name, domain, ts, day, week, prices, exact, span FROM snapshot WHERE ts >= ?",
                         int(now - FRESH))
        newest: dict = {}
        for r in rows:
            newest[r[0]] = max(newest.get(r[0], 0), r[3])
        for key, name, domain, ts, day, week, prices, exact, span in rows:
            if ts < newest[key] - SAME_CHECK:
                continue                         # a site that was not part of this brand's latest check
            s = entry(key, name)
            s["checked_at"] = max(s["checked_at"], ts)
            s["prices"] += [float(p) for p in (prices or "").split(",") if p]
            if span is None:                     # counted by the first version: wait for a recount
                s["stale"] = True
                continue
            s["day"] = (s["day"] or 0) + day
            s["exact"] = s["exact"] and bool(exact)
            s["_week"].append(week)
            s["_domains"].add(domain)
        today = _date(now)
        first = _date(now - 60 * DAY)
        rows = self._all("SELECT brand_key, domain, date, day FROM history WHERE date >= ?", first)
        by_brand: dict = {}
        for key, domain, date, day in rows:
            by_brand.setdefault(key, {}).setdefault(domain, {})[date] = day
        for key, sites in by_brand.items():
            s = out.get(key)
            if not s or s["day"] is None:
                continue
            sites = {d: v for d, v in sites.items() if d in s["_domains"]}
            dates = set(sorted({date for v in sites.values() for date in v})[-HISTORY_DAYS:])
            sites = {d: kept for d, v in sites.items() if (kept := {k: n for k, n in v.items() if k in dates})}
            latest = max(dates, default=today)            # the day the shown number belongs to
            s["days"] = len(dates)
            week = round(sum(sum(v.values()) / len(v) * HISTORY_DAYS for v in sites.values()))
            if len(dates) >= HISTORY_DAYS:
                s["week"] = week
            elif len(dates) >= 2:
                s["_estimate"] = week                 # an average day of the checks so far, times seven
            usual = [sum(day for date, day in v.items() if date != latest) / n
                     for v in sites.values() if (n := sum(1 for date in v if date != latest))]
            if len(dates - {latest}) >= 2 and sum(usual) > 0:
                s["trend"] = round(s["day"] / sum(usual), 2)
        for s in out.values():
            weeks = s.pop("_week")
            s.pop("_domains")
            if s["week"] is None and weeks and all(w is not None for w in weeks):
                s["week"] = sum(weeks)              # the pages themselves reach back a whole week
            estimate = s.pop("_estimate", None)
            if s["week"] is None:
                s["week"] = estimate
            values = sorted(s.pop("prices"))
            mid = len(values) // 2
            s["median_eur"] = (values[mid] if len(values) % 2 else round((values[mid - 1] + values[mid]) / 2, 2)) \
                if values else None
        for key, name, count in self._all(
                "SELECT brand_key, MIN(name), COUNT(*) FROM feed WHERE seen_at >= ? GROUP BY brand_key", int(now - FEED_DAYS)):
            entry(key, name)
            s = out[key]
            s.pop("prices", None), s.pop("_week", None), s.pop("_domains", None)
            s["feed_day"] = count
        return out


def _num(n: int) -> str:
    if n >= 1000:
        return f"{round(n, -2):,}".replace(",", " ")
    if n >= 100:
        return str(round(n, -1))
    return str(n)


def columns(s: dict | None) -> dict:
    """Plain words for the brand table: day, week, price, trend."""
    empty = {"day": "—", "week": "—", "price": "—", "trend": "нажмите «Проверить»"}
    if not s:
        return empty
    price = f"€{s['median_eur']:.0f}" if s.get("median_eur") else "—"
    if s.get("day") is None:
        if s.get("stale"):
            return {**empty, "price": price, "trend": "пересчитываю…"}
        return empty
    day = _num(s["day"]) if s.get("exact", True) else f"≈ {_num(s['day'])}"
    week = f"≈ {_num(s['week'])}" if s.get("week") is not None else "после 2-й проверки"
    t = s.get("trend")
    if t is None:
        trend = "после 3-й проверки"
    elif t >= 1.3:
        trend = "▲ больше обычного"
    elif t <= 0.7:
        trend = "▼ меньше обычного"
    else:
        trend = "как обычно"
    return {"day": day, "week": week, "price": price, "trend": trend}


def summarize(s: dict | None) -> str:
    """The same in one line (for copying)."""
    c = columns(s)
    return f"за 24 ч: {c['day']} · за 7 дней: {c['week']} · цена: {c['price']} · {c['trend']}"


def _of_brand(listings: list[Listing], brand: str) -> list[Listing]:
    """Vinted's text search also returns other brands mentioning the name: keep only this brand."""
    key = norm(brand)
    return [l for l in listings if norm(l.brand) == key]


class StatsCollector:
    """Background rounds over brands × sites while the app is open. Never posts anything."""

    def __init__(self, store: StatsStore, settings: Callable, client_for: Callable,
                 sleep: Callable | None = None, clock: Callable = time.time, pause: tuple = (6.0, 10.0)) -> None:
        self.store = store
        self.settings = settings          # () -> (domains for the feed, list of brands or (brand, domains) pairs)
        self.client_for = client_for      # domain -> VintedClient
        self.clock = clock
        self.pause = pause
        self._stop = threading.Event()
        self._stop.set()
        self._sleep = sleep
        self._retry_at = 0.0
        self._thread: threading.Thread | None = None
        self.on_update: Callable | None = None   # called after each brand (for the window)

    def sleep(self, seconds: float) -> bool:
        if self._sleep is not None:
            return self._sleep(seconds)
        return self._stop.wait(seconds)

    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive() and not self._stop.is_set()

    def start(self) -> None:
        if self.running:
            return
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="brand-stats")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(2)

    def _loop(self) -> None:
        while not self._stop.is_set():
            last = self.store.last_round() or 0
            wait = max(last + ROUND_EVERY, self._retry_at) - self.clock()
            if wait > 0:
                if self._stop.wait(min(wait, 600)):
                    break
                continue
            try:
                self.run_round()
            except Exception:
                log.exception("brand statistics round failed")
                self._stop.wait(600)

    def _feed(self, domain: str) -> None:
        listings = self.client_for(domain).search([], [])
        if listings:
            self.store.add_clock_point(max(l.id for l in listings), self.clock(), domain)
            self.store.observe_feed(listings, self.clock())

    def check_now(self, brand: str) -> dict | None:
        """One immediate check of a brand on the selected sites (the «Проверить» button)."""
        domains, brands = self.settings()
        for item in brands:
            if isinstance(item, tuple) and norm(item[0]) == norm(brand):
                domains = item[1]
        for domain in sorted(domains):
            try:
                self._feed(domain)                      # a fresh clock point for this site
                found = self.client_for(domain).search([], [], search_text=brand)
                self.store.save_snapshot(brand, domain, _of_brand(found, brand), self.clock(), page=found)
            except Exception as exc:
                log.warning("check %s on %s failed: %s", brand, domain, exc)
        self.store.mark_asked(brand, self.clock())
        return self.store.stats(self.clock()).get(norm(brand))

    def _refused(self, domains) -> bool:
        """Every site refused: wait for the first one to be allowed again. True = stopped meanwhile."""
        wait = pause.until_any(domains)
        return bool(wait and self.sleep(wait + 1))

    def _todays(self, brands: list, now: float) -> list:
        """The next PER_DAY brands: those of a round cut short today, else the longest unchecked ones."""
        key = lambda item: norm(item[0] if isinstance(item, tuple) else item)
        started = set(self.store.batch(now - RESUME))
        chosen = [b for b in brands if key(b) in started]
        if not chosen:
            asked = self.store.asked()
            chosen = sorted(brands, key=lambda b: asked.get(key(b), 0))[:PER_DAY]
            self.store.set_batch([key(b) for b in chosen], now)
        return chosen

    def run_round(self) -> None:
        domains, brands = self.settings()
        began, answers = self.clock(), 0
        for domain in sorted(domains):
            if self._stop.is_set() and self._sleep is None:
                return
            if self._refused(domains):
                return
            if pause.left(domain):
                continue
            try:
                self._feed(domain)
                answers += 1
            except Exception as exc:
                log.warning("stats feed on %s failed: %s", domain, exc)
            if self.sleep(random.uniform(*self.pause)):
                return
        for item in self._todays(brands, began):
            brand, brand_domains = item if isinstance(item, tuple) else (item, domains)
            for domain in sorted(brand_domains):
                if self.store.checked_since(brand, domain, self.clock() - RESUME):
                    answers += 1
                    continue
                if self._refused(brand_domains):
                    return
                if pause.left(domain):
                    continue            # Vinted refused this site a moment ago: its old numbers stay
                try:
                    listings = self.client_for(domain).search([], [], search_text=brand)
                    self.store.save_snapshot(brand, domain, _of_brand(listings, brand), self.clock(), page=listings)
                    answers += 1
                except Exception as exc:
                    log.warning("stats for %s on %s failed: %s", brand, domain, exc)
                if self.sleep(random.uniform(*self.pause)):
                    return
            if answers:                      # also when only this brand failed: it must not block the others
                self.store.mark_asked(brand, self.clock())
            if self.on_update:
                self.on_update()
        self.store.set_batch([], 0)
        if domains and not answers:
            self._retry_at = self.clock() + RETRY_AFTER
            return
        # counted from the start, so that daily rounds do not creep later and later and skip a date
        self.store.set_last_round(max(began, self.clock() - RESUME))
