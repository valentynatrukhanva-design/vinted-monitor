"""Where the requests go out from: direct or one of the proxies, sticky per site."""
from __future__ import annotations

import json
import logging
import random
import threading
import time
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("vinted_monitor")


def normalize(proxy: str) -> str:
    p = (proxy or "").strip()
    return "" if not p else (p if "://" in p else "http://" + p)


def read_file(path) -> list[str]:
    """One line — one proxy; blank lines and #comments are skipped."""
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return []
    return [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]


@dataclass
class Lane:
    id: str
    proxy: str | None
    ok: int = 0
    fails: int = 0
    cool_until: float = 0.0
    last_used: float = 0.0

    @property
    def ready(self) -> bool:
        return self.cool_until <= time.time()

    @property
    def score(self) -> float:
        return (self.ok + 1.0) / (self.fails + 2.0)


class ProxyPool:
    def __init__(self, proxies=(), cooldown: float = 600, path: Path | None = None):
        self.cooldown = cooldown
        self.path = Path(path) if path else None
        self._lock = threading.Lock()
        self.lanes = [Lane("direct", None)]
        seen = {"direct"}
        for raw in proxies or ():
            url = normalize(raw)
            if not url:
                continue
            lane = Lane(url.split("@")[-1], url)
            if lane.id in seen:
                continue
            seen.add(lane.id)
            self.lanes.append(lane)
        self._in_use: dict[str, str] = {}
        self._load()

    def for_domain(self, domain: str) -> Lane:
        with self._lock:
            lane = self._by_id(self._in_use.get(domain))
            if lane and lane.ready:
                lane.last_used = time.time()
                return lane
            return self._pick(domain)

    def other(self, domain: str, cooldown: float | None = None) -> Lane | None:
        """Mark the current lane as tired and pick another; None when there is nowhere to go."""
        with self._lock:
            cur = self._by_id(self._in_use.get(domain))
            if cur:
                cur.fails += 1
                cur.cool_until = time.time() + (cooldown or self.cooldown)
            self._in_use.pop(domain, None)
            if not any(l.ready for l in self.lanes):
                return None
            return self._pick(domain)

    def good(self, lane: Lane | None) -> None:
        if lane is None:
            return
        with self._lock:
            lane.ok += 1
            lane.fails = max(0, lane.fails - 1)
            self._save()

    def bad(self, lane: Lane | None, seconds: float | None = None) -> None:
        if lane is None:
            return
        with self._lock:
            lane.fails += 1
            lane.cool_until = time.time() + (seconds or self.cooldown)
            self._save()

    def _pick(self, domain: str) -> Lane:
        ready = [l for l in self.lanes if l.ready]
        if not ready:
            ready = [min(self.lanes, key=lambda l: l.cool_until)]
        ready.sort(key=lambda l: (-l.score, l.last_used))
        lane = random.choice(ready[:min(3, len(ready))])
        self._in_use[domain] = lane.id
        lane.last_used = time.time()
        return lane

    def _by_id(self, lane_id):
        return next((l for l in self.lanes if l.id == lane_id), None)

    def _load(self):
        if not self.path:
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        for item in data.get("lanes", []):
            lane = self._by_id(item.get("id", ""))
            if lane:
                lane.ok = int(item.get("ok", 0))
                lane.fails = int(item.get("fails", 0))
                lane.cool_until = float(item.get("cool_until", 0.0))

    def _save(self):
        if not self.path:
            return
        try:
            self.path.write_text(json.dumps({"lanes": [
                {"id": l.id, "ok": l.ok, "fails": l.fails, "cool_until": l.cool_until} for l in self.lanes
            ]}), encoding="utf-8")
        except OSError:
            log.debug("pool not saved", exc_info=True)
