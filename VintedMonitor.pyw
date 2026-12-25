"""Window version of Vinted Monitor. Run: python VintedMonitor.pyw"""
from __future__ import annotations

import sys

if "--solve-challenge" in sys.argv:          # child process that shows the «are you human?» window
    from vinted_monitor.solver import cli
    raise SystemExit(cli(sys.argv[sys.argv.index("--solve-challenge") + 1:]))


def entry():
    """The window's start function, whatever gui.py calls it."""
    from vinted_monitor import gui
    for name in ("main", "run", "start"):
        fn = getattr(gui, name, None)
        if callable(fn):
            return fn
    raise SystemExit("В vinted_monitor/gui.py нет функции main() — пришлите gui.py, поправлю запуск.")


if __name__ == "__main__":
    entry()()
