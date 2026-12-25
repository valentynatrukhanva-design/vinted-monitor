"""Updates: at every start and every 30 minutes, ask the public releases repository whether a
newer build exists; if so, download it with the program itself (so Windows SmartScreen does not ask again)
and swap the exe. A running exe cannot be overwritten on Windows, but it can be renamed:
VintedMonitor.exe -> VintedMonitor.exe.old, new file -> VintedMonitor.exe, start it, quit.
The .old file is removed at the next start. Settings and data live elsewhere and stay.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from ._version import BUILD

log = logging.getLogger("vinted_monitor")

RELEASES_REPO = "valentynatrukhanva-design/vinted-monitor-releases"
ASSET = "VintedMonitor.exe"
MIN_SIZE = 5 * 1024 * 1024        # a real build is ~40 MB; anything tiny is an error page


BUILD_ENV = "VINTED_MONITOR_BUILD"   # the Windows check pretends to be an old build with it


class UpdateError(RuntimeError):
    pass


@dataclass
class Release:
    build: int
    url: str
    size: int


def current_build() -> int:
    return int(os.environ.get(BUILD_ENV) or BUILD)


def latest(session, repo: str = RELEASES_REPO) -> Release | None:
    r = session.get(f"https://api.github.com/repos/{repo}/releases/latest",
                    headers={"Accept": "application/vnd.github+json"}, timeout=15)
    if r.status_code != 200:
        return None
    data = r.json()
    m = re.search(r"(\d+)\s*$", str(data.get("tag_name", "")))
    asset = next((a for a in data.get("assets") or [] if a.get("name") == ASSET), None)
    if not m or not asset:
        return None
    return Release(int(m.group(1)), asset["browser_download_url"], int(asset.get("size") or 0))


def newer(session, build: int | None = None) -> Release | None:
    """The release to offer, or None (also for a build made outside GitHub, build 0)."""
    build = current_build() if build is None else build
    if build <= 0:
        return None
    try:
        rel = latest(session)
    except Exception as exc:
        log.info("update check failed: %s", exc)
        return None
    return rel if rel and rel.build > build else None


def download(session, rel: Release, dest: Path, progress=None) -> Path:
    part = dest.with_name(dest.name + ".part")
    done = 0
    with session.get(rel.url, stream=True, timeout=60) as r:
        if r.status_code != 200:
            raise UpdateError(f"скачивание не удалось: HTTP {r.status_code}")
        total = int(r.headers.get("content-length") or rel.size or 0)
        with open(part, "wb") as f:
            for chunk in r.iter_content(256 * 1024):
                f.write(chunk)
                done += len(chunk)
                if progress and total:
                    progress(done / total)
    with open(part, "rb") as f:
        head = f.read(2)
    if head != b"MZ" or done < MIN_SIZE or (rel.size and done != rel.size):
        part.unlink(missing_ok=True)
        raise UpdateError("скачанный файл повреждён, попробуйте ещё раз позже")
    new = dest.with_name(dest.name + ".new")
    new.unlink(missing_ok=True)
    part.rename(new)
    return new


def swap(exe: Path, new: Path) -> None:
    """Put the new file in place of the running exe (rename works while it runs)."""
    old = exe.with_name(exe.name + ".old")
    old.unlink(missing_ok=True)
    exe.rename(old)
    try:
        new.rename(exe)
    except OSError:
        old.rename(exe)                 # put the working version back
        raise


def cleanup(exe: Path) -> None:
    for suffix in (".old", ".new", ".part"):
        try:
            exe.with_name(exe.name + suffix).unlink(missing_ok=True)
        except OSError:
            pass


def restart(exe: Path, args: list[str]) -> None:
    flags = 0x00000008 | 0x00000200 if sys.platform == "win32" else 0   # DETACHED_PROCESS | NEW_PROCESS_GROUP
    # a one-file build must unpack afresh, not reuse this process's temporary folder (it is about to go)
    env = {k: v for k, v in os.environ.items() if not k.startswith(("_PYI_", "_MEI")) and k != BUILD_ENV}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    subprocess.Popen([str(exe), *args], creationflags=flags, close_fds=True, env=env, cwd=str(exe.parent))
