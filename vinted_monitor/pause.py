"""When Vinted refuses a site's requests (403/429), leave that site alone for a while.

Shared by the monitor of both groups and the brand statistics: they all go out from one
computer. 30 minutes, then 1 hour, then 2 hours; the first answered search clears it.

A "are you human?" check: that site alone rests for a day when there is somewhere else to go
out from, and every site rests for a day when there is not. A restart does not shorten that.
"""
from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path

STEPS = (30 * 60, 60 * 60, 120 * 60)
CHALLENGE = 24 * 3600
log = logging.getLogger("vinted_monitor")
_lock = threading.Lock()
_sites: dict[str, tuple[float, int]] = {}      # domain -> (paused until, refusals in a row)
_blocked: dict[str, float] = {}                # domain -> human check on this site only
_all_until = 0.0                               # every site is left alone until then
_file: Path | None = None
clock = time.time


def _save() -> None:
    if not _file:
        return
    try:
        _file.write_text(json.dumps({"until": _all_until, "blocked": _blocked}), encoding="utf-8")
    except OSError:
        log.warning("could not save the pause", exc_info=True)


def remember_in(path: Path) -> None:
    """Keep the day-long pauses in this file, and continue ones that began before a restart."""
    global _file, _all_until
    with _lock:
        _file = Path(path)
        try:
            data = json.loads(_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):          # a broken or foreign file must not stop the program
            return
        now = clock()
        try:
            _all_until = min(float(data.get("until", 0.0)), now + CHALLENGE)
        except (TypeError, ValueError):
            _all_until = 0.0
        blocked = data.get("blocked")
        if isinstance(blocked, dict):
            for domain, until in blocked.items():
                try:
                    value = min(float(until), now + CHALLENGE)   # a wrong clock must not pause it for years
                except (TypeError, ValueError):
                    continue
                if value > now:
                    _blocked[str(domain)] = value


def challenged() -> None:
    """Vinted asked for a human check: no requests to any site for a day."""
    global _all_until
    with _lock:
        if _all_until > clock():
            return
        _all_until = clock() + CHALLENGE
        _save()


def blocked(domain: str) -> float:
    """A human check on this site only: leave it alone for a day, the others keep working."""
    with _lock:
        _blocked[domain] = max(_blocked.get(domain, 0.0), clock() + CHALLENGE)
        _save()
        return _blocked[domain]


def refused(domain: str) -> float:
    with _lock:
        until, n = _sites.get(domain, (0.0, 0))
        if until > clock():                     # another part of the program already noted this refusal
            return until
        until = clock() + STEPS[min(n, len(STEPS) - 1)]
        _sites[domain] = (until, n + 1)
        return until


def answered(domain: str) -> None:
    with _lock:
        _sites.pop(domain, None)
        if _blocked.pop(domain, 0.0):
            _save()


def left(domain: str) -> float:
    """Seconds until the site may be asked again (0: now)."""
    with _lock:
        own = max(_sites.get(domain, (0.0, 0))[0], _blocked.get(domain, 0.0))
        return max(0.0, max(_all_until, own) - clock())


def until_any(domains) -> float:
    """Seconds until at least one of the sites may be asked."""
    return min((left(d) for d in domains), default=0.0)


def reset() -> None:
    global _all_until, _file
    with _lock:
        _all_until, _file = 0.0, None
        _sites.clear()
        _blocked.clear()


def words(domain: str) -> str:
    now = clock()
    until = time.localtime(now + left(domain) + 59)
    if _all_until > now:
        return ("Vinted включил проверку «вы человек?», программа ничего не запрашивает до "
                + time.strftime("%d.%m %H:%M", until))
    if _blocked.get(domain, 0.0) > now:
        return ("Vinted просит проверку «вы человек?» на этом сайте, программа ждёт до "
                + time.strftime("%d.%m %H:%M", until))
    return f"Vinted ограничил запросы, программа ждёт до {time.strftime('%H:%M', until)}"
