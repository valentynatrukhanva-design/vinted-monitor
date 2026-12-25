"""When Vinted refuses a site's requests (403/429), leave that site alone for a while.

Shared by the monitor of both groups and the brand statistics: they all go out from one
computer. 30 minutes, then 1 hour, then 2 hours; the first answered search clears it.

A "are you human?" check (Cloudflare challenge) is different: Vinted does not want the program right now.
All sites are left alone for a day, and a restart does not shorten that (kept in a small file).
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
_all_until = 0.0                               # every site is left alone until then
_file: Path | None = None
clock = time.time


def remember_in(path: Path) -> None:
    """Keep the day-long pause in this file, and continue one that began before a restart."""
    global _file, _all_until
    with _lock:
        _file = Path(path)
        try:
            until = float(json.loads(_file.read_text(encoding="utf-8"))["until"])
        except (OSError, ValueError, KeyError, TypeError):
            return
        _all_until = min(until, clock() + CHALLENGE)     # a wrong computer clock must not pause it for years


def challenged() -> None:
    """Vinted asked for a human check: no requests to any site for a day."""
    global _all_until
    with _lock:
        if _all_until > clock():
            return
        _all_until = clock() + CHALLENGE
        if _file:
            try:
                _file.write_text(json.dumps({"until": _all_until}), encoding="utf-8")
            except OSError:
                log.warning("could not save the pause", exc_info=True)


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


def left(domain: str) -> float:
    """Seconds until the site may be asked again (0: now)."""
    with _lock:
        return max(0.0, max(_all_until, _sites.get(domain, (0.0, 0))[0]) - clock())


def until_any(domains) -> float:
    """Seconds until at least one of the sites may be asked."""
    return min((left(d) for d in domains), default=0.0)


def reset() -> None:
    global _all_until, _file
    with _lock:
        _all_until, _file = 0.0, None
        _sites.clear()


def words(domain: str) -> str:
    until = time.localtime(clock() + left(domain) + 59)
    if _all_until > clock():
        return ("Vinted включил проверку «вы человек?», программа ничего не запрашивает до "
                + time.strftime("%d.%m %H:%M", until))
    return f"Vinted ограничил запросы, программа ждёт до {time.strftime('%H:%M', until)}"
