"""Getting past «are you human?»: one cookie, then ordinary requests go through."""
from __future__ import annotations

import json
import logging
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

log = logging.getLogger("vinted_monitor")
MARK = "--solve-challenge"


def solve_webview(url: str, proxy: str | None = None, timeout: float = 180) -> dict[str, str]:
    """A real browser window on the same exit; closes itself once datadome is in the jar."""
    import webview

    if proxy:
        os.environ["WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"] = f"--proxy-server={proxy}"

    found: dict[str, str] = {}
    window = webview.create_window("Vinted — подтверди, что ты человек", url, width=560, height=780)

    def watch():
        end = time.time() + timeout
        while time.time() < end and not found:
            try:
                cookies = window.get_cookies() or []
                if any(c.name == "datadome" and c.value and len(c.value) > 20 for c in cookies):
                    found.update({c.name: c.value for c in cookies})
            except Exception:
                log.debug("cookies not ready", exc_info=True)
            time.sleep(0.5)
        try:
            window.destroy()
        except Exception:
            pass

    webview.start(watch, private_mode=False, gui="edgechromium")
    return found


def solve(url: str, proxy: str | None = None, timeout: float = 180) -> dict[str, str]:
    """Same thing in a child process: the GUI already owns the main thread."""
    out = Path(tempfile.gettempdir()) / f"vinted_challenge_{os.getpid()}_{int(time.time())}.json"
    if getattr(sys, "frozen", False):
        cmd = [sys.executable, MARK, url, proxy or "", str(out)]
    else:
        cmd = [sys.executable, "-m", "vinted_monitor.solver", url, proxy or "", str(out)]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout + 60)
    except Exception:
        log.warning("challenge window did not start", exc_info=True)
        return {}
    cookies: dict[str, str] = {}
    try:
        if out.exists():
            cookies = json.loads(out.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        cookies = {}
    finally:
        try:
            out.unlink(missing_ok=True)
        except OSError:
            pass
    if not cookies:
        for line in reversed((proc.stdout or "").splitlines()):
            if line.startswith("{"):
                try:
                    cookies = json.loads(line) or {}
                except ValueError:
                    cookies = {}
                break
    if not cookies:
        log.warning("challenge window gave no cookie: %s", (proc.stderr or "")[-300:])
    return cookies


def cli(argv: list[str]) -> int:
    url = argv[0] if argv else ""
    proxy = argv[1] if len(argv) > 1 else ""
    target = argv[2] if len(argv) > 2 else ""
    cookies = solve_webview(url, proxy or None)
    if target:
        try:
            Path(target).write_text(json.dumps(cookies), encoding="utf-8")
        except OSError:
            log.warning("could not write the challenge result", exc_info=True)
    print(json.dumps(cookies), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(cli(sys.argv[1:]))
